"""
Peer-to-Peer Video Engine with Encrypted Video Frames
- Captures video from webcam using OpenCV
- Compresses frames using JPEG encoding
- Encrypts frames with shared key (obtained from AudioEngine)
- Streams encrypted video frames over UDP
- Receives and decrypts video frames from peer
"""

import socket
import threading
import cv2
import sys
import time
import queue
import numpy as np

# Cryptography imports
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.backends import default_backend

# Video settings
FRAME_WIDTH = 320
FRAME_HEIGHT = 240
FRAME_RATE = 15
JPEG_QUALITY = 70

# Jitter buffer for smooth video playback
VIDEO_BUFFER_SIZE = 5

def debug_print(msg):
    """Print debug messages to console"""
    print(f"[VIDEO] {msg}", file=sys.stdout, flush=True)


class VideoHandler:
    def __init__(self):
        # Sockets (will be set by parent app)
        self.udp_socket = None
        self.peer_address = None
        self.video_udp_port = None
        
        # Video capture
        self.cap = None
        self.running = False
        self.send_thread = None
        self.recv_thread = None
        
        # Encryption
        self.cipher_key = None  # Shared key from AudioEngine
        self.nonce_counter = 0
        
        # Video buffers
        self.recv_buffer = queue.Queue(maxsize=VIDEO_BUFFER_SIZE)
        self.display_frame = None  # Current frame to display
        self.local_frame = None  # Current local camera frame
        self.local_frame_lock = threading.Lock()  # Thread-safe access
        
        # Video control
        self.muted = False  # Mute outgoing video (camera)
        
        # Disconnect handling
        self.disconnect_event = threading.Event()  # Signal to stop video
    
    def set_encryption_key(self, key):
        """Set the shared encryption key from AudioEngine"""
        self.cipher_key = key
        debug_print(f"VideoEngine: Encryption key set ({len(key)} bytes)")
    
    def bind_socket(self, port):
        """Bind video to its own UDP socket and port"""
        try:
            self.udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            
            # Try to bind
            try:
                self.udp_socket.bind(('0.0.0.0', port))
            except OSError as e:
                debug_print(f"VideoEngine: Port {port} in use, trying with port 0 (auto-assign)")
                self.udp_socket.bind(('0.0.0.0', 0))
                port = self.udp_socket.getsockname()[1]
                debug_print(f"VideoEngine: Auto-assigned port {port}")
            
            self.udp_socket.settimeout(1.0)
            self.video_udp_port = port
            debug_print(f"VideoEngine: Video socket bound to port {port}")
            return True
        except Exception as e:
            debug_print(f"VideoEngine: Failed to bind socket: {e}")
            return False
    
    def set_peer_address(self, peer_ip, peer_video_port):
        """Set the peer's address for sending video"""
        self.peer_address = (peer_ip, peer_video_port)
        debug_print(f"VideoEngine: Peer address set to {self.peer_address}")
    
    def _encrypt_frame(self, frame_data):
        """Encrypt video frame using AES-256-GCM"""
        if not self.cipher_key:
            return None
        
        # Generate nonce (first 4 bytes are counter, rest are random)
        nonce = np.random.bytes(8) + self.nonce_counter.to_bytes(4, 'big')
        self.nonce_counter = (self.nonce_counter + 1) & 0xFFFFFFFF
        
        cipher = AESGCM(self.cipher_key)
        ciphertext = cipher.encrypt(nonce, frame_data, None)
        
        # Return nonce + ciphertext
        return nonce + ciphertext
    
    def _decrypt_frame(self, encrypted_data):
        """Decrypt video frame using AES-256-GCM"""
        if not self.cipher_key or len(encrypted_data) < 12:
            return None
        
        try:
            nonce = encrypted_data[:12]
            ciphertext = encrypted_data[12:]
            
            cipher = AESGCM(self.cipher_key)
            frame_data = cipher.decrypt(nonce, ciphertext, None)
            return frame_data
        except Exception as e:
            debug_print(f"Decryption error: {e}")
            return None
    
    def _compress_frame(self, frame):
        """Compress frame using JPEG"""
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        return buffer.tobytes()
    
    def _decompress_frame(self, frame_data):
        """Decompress frame from JPEG"""
        try:
            frame = cv2.imdecode(np.frombuffer(frame_data, dtype=np.uint8), cv2.IMREAD_COLOR)
            return frame
        except Exception as e:
            debug_print(f"Decompression error: {e}")
            return None
    
    def _send_video(self):
        """Capture video frames, compress, encrypt, and send"""
        debug_print("VideoEngine: _send_video thread started")
        
        self.cap = cv2.VideoCapture(0)
        if not self.cap.isOpened():
            debug_print("ERROR: Could not open camera")
            return
        
        # Set camera resolution and FPS
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
        self.cap.set(cv2.CAP_PROP_FPS, FRAME_RATE)
        
        frame_count = 0
        last_time = time.time()
        no_key_warning = False
        no_peer_warning = False
        
        try:
            while self.running:
                ret, frame = self.cap.read()
                
                if not ret:
                    debug_print("Failed to read frame from camera")
                    continue
                
                # Resize frame
                frame = cv2.resize(frame, (FRAME_WIDTH, FRAME_HEIGHT))
                
                # Store local frame for display (thread-safe)
                with self.local_frame_lock:
                    self.local_frame = frame.copy()
                
                # Skip sending frame if muted (camera off)
                if not self.muted:
                    # Validate we have encryption key and peer address
                    if not self.cipher_key:
                        if not no_key_warning:
                            debug_print("WARNING: No encryption key set for video")
                            no_key_warning = True
                    elif not self.peer_address:
                        if not no_peer_warning:
                            debug_print("WARNING: No peer address set for video")
                            no_peer_warning = True
                    else:
                        # Compress frame
                        compressed = self._compress_frame(frame)
                        
                        # Encrypt frame
                        encrypted = self._encrypt_frame(compressed)
                        
                        if encrypted:
                            try:
                                self.udp_socket.sendto(encrypted, self.peer_address)
                                frame_count += 1
                                if frame_count % 10 == 0:
                                    debug_print(f"VideoEngine: Sent {frame_count} encrypted frames")
                            except Exception as e:
                                debug_print(f"Send error: {e}")
                
                # Control frame rate
                frame_time = 1.0 / FRAME_RATE
                actual_time = time.time() - last_time
                if actual_time < frame_time:
                    time.sleep(frame_time - actual_time)
                last_time = time.time()
        
        except Exception as e:
            if self.running:
                debug_print(f"_send_video error: {e}")
        
        finally:
            if self.cap:
                self.cap.release()
            debug_print(f"VideoEngine: _send_video thread ended (sent {frame_count} frames)")
    
    def _receive_video(self):
        """Receive encrypted video frames, decrypt, and buffer"""
        debug_print("VideoEngine: _receive_video thread started")
        
        frame_count = 0
        error_count = 0
        timeout_count = 0
        
        try:
            while self.running and not self.disconnect_event.is_set():
                try:
                    # Validate socket exists before receiving
                    if not self.udp_socket or not self.running:
                        break
                    
                    # Set socket timeout
                    if self.udp_socket.gettimeout() is None:
                        self.udp_socket.settimeout(1.0)
                    
                    # Receive encrypted frame
                    data, addr = self.udp_socket.recvfrom(65535)
                    
                    # Decrypt frame
                    compressed = self._decrypt_frame(data)
                    
                    if compressed:
                        # Decompress frame
                        frame = self._decompress_frame(compressed)
                        
                        if frame is not None:
                            # Try to add to buffer (drop oldest if full)
                            try:
                                self.recv_buffer.put_nowait(frame)
                                frame_count += 1
                                if frame_count % 10 == 0:
                                    debug_print(f"VideoEngine: Received {frame_count} frames")
                            except queue.Full:
                                try:
                                    self.recv_buffer.get_nowait()
                                    self.recv_buffer.put_nowait(frame)
                                except:
                                    pass
                        else:
                            error_count += 1
                            if error_count % 20 == 0:
                                debug_print(f"VideoEngine: Decompression errors: {error_count}")
                    else:
                        error_count += 1
                        if error_count % 20 == 0:
                            debug_print(f"VideoEngine: Decryption errors: {error_count}")
                
                except socket.timeout:
                    timeout_count += 1
                    continue
                except OSError as e:
                    if self.running:
                        debug_print(f"Receive OSError (socket closed): {e}")
                    break
                except Exception as e:
                    if self.running:
                        debug_print(f"Receive error: {e}")
                    break
        
        except Exception as e:
            if self.running:
                debug_print(f"_receive_video error: {e}")
        
        finally:
            debug_print(f"VideoEngine: _receive_video thread ended (received {frame_count} frames, {error_count} errors)")
    
    def start_video(self):
        """Start video capture and streaming"""
        if self.running:
            return
        
        self.running = True
        self.disconnect_event.clear()
        self.nonce_counter = 0
        
        self.send_thread = threading.Thread(target=self._send_video, daemon=True)
        self.send_thread.start()
        
        self.recv_thread = threading.Thread(target=self._receive_video, daemon=True)
        self.recv_thread.start()
        
        debug_print("VideoEngine: Video streams started")
    
    def stop_video(self):
        """Stop video capture and streaming"""
        if not self.running:
            debug_print("VideoEngine: Already stopped, skipping")
            return
        
        self.running = False
        self.disconnect_event.set()  # Signal to all threads
        debug_print("VideoEngine: Stop flag set, waiting for threads...")
        
        # Give threads a moment to detect running=False and exit
        time.sleep(0.1)
        
        # Close socket to unblock recvfrom()
        try:
            if self.udp_socket:
                self.udp_socket.close()
                debug_print("VideoEngine: Video socket closed")
                self.udp_socket = None
        except Exception as e:
            debug_print(f"VideoEngine: Socket close error: {e}")
        
        # Wait for threads with timeout
        if self.send_thread:
            self.send_thread.join(timeout=2.0)
            if self.send_thread.is_alive():
                debug_print("VideoEngine: Send thread still alive after timeout")
        if self.recv_thread:
            self.recv_thread.join(timeout=2.0)
            if self.recv_thread.is_alive():
                debug_print("VideoEngine: Recv thread still alive after timeout")
        
        # Clear buffer
        while not self.recv_buffer.empty():
            try:
                self.recv_buffer.get_nowait()
            except:
                break
        
        self.send_thread = None
        self.recv_thread = None
        debug_print("VideoEngine: Video streams stopped")
    
    def get_local_frame(self):
        """Get current local camera frame (for display)"""
        # Thread-safe access to local frame captured by _send_video
        with self.local_frame_lock:
            if self.local_frame is not None:
                return self.local_frame.copy()
        return None
    
    def get_remote_frame(self):
        """Get frame from peer (non-blocking)"""
        try:
            return self.recv_buffer.get_nowait()
        except queue.Empty:
            return None
    
    def toggle_camera(self):
        """Toggle camera on/off"""
        self.muted = not self.muted
        status = "OFF" if self.muted else "ON"
        debug_print(f"Camera: {status}")
        return self.muted
    
    def cleanup(self):
        """Cleanup video resources"""
        self.stop_video()
        if self.cap:
            self.cap.release()
        debug_print("VideoEngine: Cleanup complete")

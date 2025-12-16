"""
Simple Peer-to-Peer Audio Engine with Encrypted Audio
- One peer HOSTS (listens for connection)
- Other peer JOINS (connects to host)
- Diffie-Hellman key exchange for secure key negotiation
- AES-256-GCM encryption for all audio packets
"""

import socket
import threading
import pyaudio
import sys
import time
import queue
import numpy as np

# Cryptography imports
from cryptography.hazmat.primitives.asymmetric import dh
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.backends import default_backend

# Audio settings
CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000

# Jitter buffer settings
JITTER_BUFFER_SIZE = 8  # packets to buffer before playing

def debug_print(msg):
    """Print debug messages to console"""
    print(f"[AUDIO] {msg}", file=sys.stdout, flush=True)


class AudioHandler:
    # Class variable - shared DH parameters (generated once)
    dh_parameters = None
    
    def __init__(self):
        self.audio = pyaudio.PyAudio()
        self.running = False
        
        # Sockets
        self.tcp_socket = None  # For connection setup
        self.udp_socket = None  # For audio data
        self.listen_socket = None  # For host mode listening (separate from tcp_socket)
        
        # Peer info
        self.peer_address = None
        self.local_udp_port = None
        self.is_host = False  # Track if we're the host or joiner
        
        # Callbacks
        self.on_connected = None
        self.on_disconnected = None
        self.on_error = None
        
        # Threads
        self.send_thread = None
        self.recv_thread = None
        self.host_accept_thread = None  # For host's accept loop
        
        # Jitter buffer for smooth playback
        self.jitter_buffer = queue.Queue(maxsize=JITTER_BUFFER_SIZE)
        
        # Encryption
        self.cipher = None  # AES cipher for encryption/decryption
        self.shared_secret = None  # Shared secret from DH key exchange
        self.nonce_counter = 0  # Counter for nonces
        self.cipher_key = None  # Derived encryption key
        
        # Audio control
        self.muted = False  # Mute incoming audio
        
        # Disconnect handling
        self.disconnect_event = threading.Event()  # Signal to stop the call
        self.local_disconnect = False  # Track if we initiated the disconnect
    
    @classmethod
    def generate_dh_parameters(cls):
        """Generate DH parameters once (call this at app startup)"""
        if cls.dh_parameters is None:
            debug_print("AudioEngine: Pre-generating DH parameters (this may take 10-30 seconds)...")
            cls.dh_parameters = dh.generate_parameters(generator=2, key_size=2048, backend=default_backend())
            debug_print("AudioEngine: DH parameters ready")
    
    # ============ ENCRYPTION ============
    
    def _setup_encryption(self):
        """Setup AES-256-GCM cipher from shared secret"""
        if not self.shared_secret:
            return
        
        # Derive 32-byte key from shared secret using HKDF
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=b'audio_encryption',
            backend=default_backend()
        )
        
        key = hkdf.derive(self.shared_secret)
        self.cipher_key = key
        debug_print(f"Encryption: AES-256-GCM key derived ({len(key)} bytes)")
    
    def _encrypt_packet(self, data):
        """Encrypt audio packet with AES-256-GCM"""
        if not self.cipher_key:
            return data  # No encryption if key not set
        
        try:
            # Generate 12-byte nonce (IV)
            nonce = self.nonce_counter.to_bytes(12, 'big')
            self.nonce_counter += 1
            
            # Encrypt with GCM (includes authentication)
            cipher = AESGCM(self.cipher_key)
            ciphertext = cipher.encrypt(nonce, data, None)
            
            # Return format: [nonce:12][ciphertext]
            return nonce + ciphertext
        except Exception as e:
            debug_print(f"Encrypt error: {e}")
            return data
    
    def _decrypt_packet(self, encrypted_data):
        """Decrypt audio packet with AES-256-GCM"""
        if not self.cipher_key or len(encrypted_data) < 12:
            return encrypted_data  # No decryption if key not set or data too short
        
        try:
            # Extract nonce and ciphertext
            nonce = encrypted_data[:12]
            ciphertext = encrypted_data[12:]
            
            # Decrypt and verify authentication
            cipher = AESGCM(self.cipher_key)
            plaintext = cipher.decrypt(nonce, ciphertext, None)
            
            return plaintext
        except Exception as e:
            debug_print(f"Decrypt error: {e}")
            return encrypted_data
    
    def _recv_exact(self, conn, num_bytes):
        """Receive exactly num_bytes from connection (handles partial reads)"""
        data = b''
        while len(data) < num_bytes:
            try:
                chunk = conn.recv(num_bytes - len(data))
                if not chunk:
                    raise Exception("Connection closed")
                data += chunk
            except socket.timeout:
                raise Exception(f"Timeout receiving {num_bytes} bytes (got {len(data)})")
        return data
        
    # ============ HOST MODE ============
    
    def _dh_key_exchange(self, conn, is_host=False):
        """Perform Diffie-Hellman key exchange over TCP connection"""
        try:
            # Set timeout to prevent hanging
            conn.settimeout(30)
            
            debug_print("DH: Using pre-generated parameters...")
            # Use class-level pre-generated parameters
            parameters = AudioHandler.dh_parameters
            
            if parameters is None:
                raise Exception("DH parameters not initialized. Call AudioHandler.generate_dh_parameters() at startup")
            
            debug_print("DH: Generating private key...")
            # Generate our private key
            private_key = parameters.generate_private_key()
            public_key = private_key.public_key()
            
            # Get public key bytes
            public_bytes = public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
            
            # Get parameters bytes
            params_bytes = parameters.parameter_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.ParameterFormat.PKCS3
            )
            
            if is_host:
                # HOST: Send params and pubkey first
                debug_print("DH: Host sending parameters and public key...")
                msg = len(params_bytes).to_bytes(4, 'big') + params_bytes + len(public_bytes).to_bytes(4, 'big') + public_bytes
                conn.sendall(msg)
                
                # HOST: Receive joiner's pubkey
                debug_print("DH: Host waiting for joiner's public key...")
                peer_pubkey_len = int.from_bytes(self._recv_exact(conn, 4), 'big')
                peer_pubkey_bytes = self._recv_exact(conn, peer_pubkey_len)
            else:
                # JOINER: Receive host's params and pubkey first
                debug_print("DH: Joiner waiting for host parameters and public key...")
                params_len = int.from_bytes(self._recv_exact(conn, 4), 'big')
                params_bytes = self._recv_exact(conn, params_len)
                
                # Load host's parameters
                parameters = serialization.load_pem_parameters(params_bytes, backend=default_backend())
                
                # Load host's public key
                pubkey_len = int.from_bytes(self._recv_exact(conn, 4), 'big')
                peer_pubkey_bytes = self._recv_exact(conn, pubkey_len)
                
                # Generate our key with host's parameters
                private_key = parameters.generate_private_key()
                public_key = private_key.public_key()
                public_bytes = public_key.public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo
                )
                
                # JOINER: Send our pubkey back
                debug_print("DH: Joiner sending public key...")
                msg = len(public_bytes).to_bytes(4, 'big') + public_bytes
                conn.sendall(msg)
            
            # Load peer's public key
            peer_public_key = serialization.load_pem_public_key(peer_pubkey_bytes, backend=default_backend())
            
            # Compute shared secret
            debug_print("DH: Computing shared secret...")
            self.shared_secret = private_key.exchange(peer_public_key)
            
            # Derive encryption key from shared secret
            self._setup_encryption()
            
            debug_print("DH: Key exchange complete! Encryption ready.")
            return True
            
        except Exception as e:
            debug_print(f"DH: Error - {e}")
            if self.on_error:
                self.on_error(f"DH key exchange failed: {str(e)}")
            return False
    
    # ============ HOST MODE ============
    
    def host_call(self, port):
        """Host a call - wait for someone to connect"""
        try:
            self.is_host = True
            self.disconnect_event.clear()
            
            # TCP socket to accept connection
            self.listen_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.listen_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listen_socket.bind(('0.0.0.0', port))
            self.listen_socket.listen(1)
            self.listen_socket.settimeout(1.0)  # 1 second timeout to allow checking disconnect_event
            
            # UDP socket for audio (same port)
            self.udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp_socket.bind(('0.0.0.0', port))
            self.udp_socket.settimeout(1.0)  # 1 second timeout on recv
            self.local_udp_port = port
            
            # Wait for connection in background thread
            self.host_accept_thread = threading.Thread(target=self._wait_for_peer, daemon=True)
            self.host_accept_thread.start()
            
            return True
        except Exception as e:
            if self.on_error:
                self.on_error(str(e))
            return False
    
    def _wait_for_peer(self):
        """Wait for a peer to connect (runs in thread)"""
        try:
            while not self.disconnect_event.is_set():
                try:
                    debug_print("Host: Waiting for TCP connection...")
                    conn, addr = self.listen_socket.accept()
                    debug_print(f"Host: Peer connected from {addr}")
                    
                    # Perform Diffie-Hellman key exchange FIRST (as host)
                    debug_print("Host: Starting DH key exchange...")
                    if not self._dh_key_exchange(conn, is_host=True):
                        conn.close()
                        return
                    
                    # Receive peer's UDP port
                    peer_port_data = conn.recv(1024).decode()
                    peer_udp_port = int(peer_port_data)
                    self.peer_address = (addr[0], peer_udp_port)
                    debug_print(f"Host: Peer UDP port is {peer_udp_port}")
                    
                    # Send our UDP port back
                    conn.send(str(self.local_udp_port).encode())
                    debug_print(f"Host: Sent our UDP port {self.local_udp_port}")
                    
                    # CLOSE TCP connection (no longer needed, use UDP for audio)
                    conn.close()
                    debug_print(f"Host: TCP connection closed, audio will use UDP")
                    
                    # Start audio streams (uses UDP)
                    self._start_audio()
                    
                    if self.on_connected:
                        self.on_connected(addr[0])
                    
                    # Now listen for disconnect signal on UDP (special packet)
                    self._monitor_disconnect_signal()
                    
                except socket.timeout:
                    continue
                except Exception as e:
                    if not self.disconnect_event.is_set():
                        debug_print(f"Host: Connection error: {e}")
                    break
        except Exception as e:
            debug_print(f"Host: Fatal error waiting for peer: {e}")
            if self.on_error:
                self.on_error(f"Host error: {str(e)}")
    
    # ============ JOIN MODE ============
    
    def join_call(self, host_ip, host_port):
        """Join a hosted call"""
        try:
            self.is_host = False
            self.disconnect_event.clear()
            
            debug_print(f"Join: Creating UDP socket...")
            # UDP socket for audio (any available port)
            self.udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp_socket.bind(('0.0.0.0', 0))
            self.udp_socket.settimeout(1.0)  # 1 second timeout on recv
            self.local_udp_port = self.udp_socket.getsockname()[1]
            debug_print(f"Join: Our UDP port is {self.local_udp_port}")
            
            # Connect to host via TCP
            debug_print(f"Join: Connecting to {host_ip}:{host_port} via TCP...")
            self.tcp_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.tcp_socket.settimeout(10)
            self.tcp_socket.connect((host_ip, host_port))
            debug_print(f"Join: TCP connected")
            
            # Perform Diffie-Hellman key exchange FIRST (as joiner)
            debug_print("Join: Starting DH key exchange...")
            if not self._dh_key_exchange(self.tcp_socket, is_host=False):
                self.tcp_socket.close()
                self.tcp_socket = None
                return False
            
            # Send our UDP port
            self.tcp_socket.send(str(self.local_udp_port).encode())
            debug_print(f"Join: Sent our UDP port {self.local_udp_port}")
            
            # Receive host's UDP port
            host_port_data = self.tcp_socket.recv(1024).decode()
            host_udp_port = int(host_port_data)
            self.peer_address = (host_ip, host_udp_port)
            debug_print(f"Join: Host UDP port is {host_udp_port}")
            
            # CLOSE TCP connection (no longer needed, use UDP for audio)
            self.tcp_socket.close()
            self.tcp_socket = None
            debug_print(f"Join: TCP connection closed, audio will use UDP")
            
            # Start audio (uses UDP)
            self._start_audio()
            
            if self.on_connected:
                self.on_connected(host_ip)
            
            # Monitor for disconnect signal on UDP (special packet)
            thread = threading.Thread(target=self._monitor_disconnect_signal, daemon=True)
            thread.start()
            
            return True
        except Exception as e:
            debug_print(f"Join: Error - {e}")
            if self.on_error:
                self.on_error(f"Join error: {str(e)}")
            return False
    
    # ============ AUDIO HANDLING ============
    
    def _start_audio(self):
        """Start sending and receiving audio"""
        self.running = True
        
        # Start threads and store references
        self.send_thread = threading.Thread(target=self._send_audio, daemon=True)
        self.recv_thread = threading.Thread(target=self._receive_audio, daemon=True)
        
        self.send_thread.start()
        self.recv_thread.start()
    
    def _send_audio(self):
        """Capture from mic and send to peer (with encryption)"""
        try:
            debug_print("Send: Opening mic stream...")
            stream = self.audio.open(
                format=FORMAT,
                channels=CHANNELS,
                rate=RATE,
                input=True,
                frames_per_buffer=CHUNK
            )
            debug_print("Send: Mic stream opened, starting capture...")
            
            sent_count = 0
            while self.running:
                try:
                    data = stream.read(CHUNK, exception_on_overflow=False)
                    
                    # Apply simple noise gate - suppress very quiet audio
                    audio_array = np.frombuffer(data, dtype=np.int16)
                    amplitude = np.abs(audio_array).mean()
                    
                    # Only send if amplitude is above noise threshold
                    if amplitude > 100:
                        # ENCRYPT the packet before sending
                        encrypted_data = self._encrypt_packet(data)
                        self.udp_socket.sendto(encrypted_data, self.peer_address)
                        sent_count += 1
                        if sent_count % 50 == 0:
                            debug_print(f"Send: Sent {sent_count} packets")
                    
                except Exception as e:
                    debug_print(f"Send: Error sending - {e}")
                    break
            
            stream.stop_stream()
            stream.close()
            debug_print(f"Send: Mic stream closed. Total packets sent: {sent_count}")
        except Exception as e:
            debug_print(f"Send: Fatal error - {e}")
            if self.on_error:
                self.on_error(f"Send error: {str(e)}")
    
    def _receive_audio(self):
        """Receive from peer and play on speaker (with jitter buffering)"""
        try:
            debug_print("Receive: Opening speaker stream...")
            stream = self.audio.open(
                format=FORMAT,
                channels=CHANNELS,
                rate=RATE,
                output=True,
                frames_per_buffer=CHUNK
            )
            debug_print("Receive: Speaker stream opened, buffering initial packets...")
            
            # Start packet receiver thread
            recv_thread = threading.Thread(target=self._receive_packets, daemon=True)
            recv_thread.start()
            
            # Buffer initial packets
            time.sleep(0.2)
            
            recv_count = 0
            silence_count = 0
            
            while self.running:
                try:
                    # Get from jitter buffer with timeout
                    data = self.jitter_buffer.get(timeout=0.5)
                    
                    # Only play if not muted
                    if not self.muted:
                        stream.write(data)
                        recv_count += 1
                        silence_count = 0
                        if recv_count % 50 == 0:
                            debug_print(f"Receive: Played {recv_count} packets")
                    else:
                        # Still consume from buffer but don't play
                        silence_count = 0
                except queue.Empty:
                    silence_count += 1
                    if silence_count > 5:  # No audio for ~2 seconds
                        debug_print("Receive: No audio, waiting...")
                    continue
            
            stream.stop_stream()
            stream.close()
            debug_print(f"Receive: Speaker stream closed. Total packets played: {recv_count}")
        except Exception as e:
            debug_print(f"Receive: Fatal error - {e}")
            if self.on_error:
                self.on_error(f"Receive error: {str(e)}")
    
    def _receive_packets(self):
        """Receive UDP packets, decrypt them, and put in jitter buffer"""
        self.udp_socket.settimeout(2.0)
        
        while self.running:
            try:
                encrypted_data, addr = self.udp_socket.recvfrom(4096)
                if encrypted_data:
                    # DECRYPT the packet
                    decrypted_data = self._decrypt_packet(encrypted_data)
                    
                    # Try to add to buffer, drop if full
                    try:
                        self.jitter_buffer.put_nowait(decrypted_data)
                    except queue.Full:
                        pass  # Drop packet if buffer is full
            except socket.timeout:
                continue
            except Exception as e:
                if self.running:
                    debug_print(f"Receive: Packet error - {e}")
                break
    
    # ============ CONTROL ============
    
    def _monitor_disconnect_signal(self):
        """Monitor UDP socket for special disconnect signal packet"""
        try:
            debug_print("Monitor: Listening for disconnect signal...")
            self.udp_socket.settimeout(2.0)
            
            while self.running and not self.disconnect_event.is_set():
                try:
                    # Listen for special "DISCONNECT" packet
                    data, addr = self.udp_socket.recvfrom(1024)
                    if data == b"DISCONNECT":
                        # Check if this is from peer (not our own)
                        if not self.local_disconnect:
                            debug_print("Monitor: Received disconnect signal from peer")
                            # Peer is disconnecting
                            self.running = False
                            self.disconnect_event.set()
                            if self.on_disconnected:
                                self.on_disconnected()
                        else:
                            debug_print("Monitor: Ignoring own disconnect signal")
                        break
                except socket.timeout:
                    continue
                except Exception as e:
                    if self.running and not self.disconnect_event.is_set():
                        debug_print(f"Monitor: Error - {e}")
                    break
            
            debug_print("Monitor: Exiting disconnect monitor")
        except Exception as e:
            debug_print(f"Monitor: Fatal error - {e}")
    
    def toggle_mute(self):
        """Toggle mute on/off for incoming audio"""
        self.muted = not self.muted
        status = "ON" if self.muted else "OFF"
        debug_print(f"Mute: {status}")
        return self.muted
    
    def end_call(self):
        """End the call and cleanup"""
        if not self.running:
            debug_print("EndCall: Already stopped, skipping cleanup")
            return
        
        debug_print("EndCall: Stopping audio...")
        self.running = False
        self.local_disconnect = True  # Mark that WE initiated the disconnect
        self.disconnect_event.set()  # Signal disconnect to all threads
        
        # Give threads a moment to detect changes and exit
        time.sleep(0.1)
        
        # Send disconnect signal to peer via UDP (if we have a peer address)
        try:
            if self.peer_address and self.udp_socket:
                debug_print(f"EndCall: Sending disconnect signal to {self.peer_address}")
                self.udp_socket.sendto(b"DISCONNECT", self.peer_address)
        except Exception as e:
            debug_print(f"EndCall: Error sending disconnect signal: {e}")
        
        # Close TCP socket if it exists
        try:
            if self.tcp_socket:
                self.tcp_socket.close()
                debug_print("EndCall: TCP socket closed")
                self.tcp_socket = None
        except Exception as e:
            debug_print(f"EndCall: TCP close error: {e}")
        
        # Close listen socket (only used by host)
        try:
            if self.listen_socket:
                self.listen_socket.close()
                debug_print("EndCall: Listen socket closed")
                self.listen_socket = None
        except Exception as e:
            debug_print(f"EndCall: Listen close error: {e}")
        
        # Close UDP socket
        try:
            if self.udp_socket:
                self.udp_socket.close()
                debug_print("EndCall: UDP socket closed")
                self.udp_socket = None
        except Exception as e:
            debug_print(f"EndCall: UDP close error: {e}")
        
        # Wait for threads with timeout
        if self.send_thread:
            self.send_thread.join(timeout=2.0)
            if self.send_thread.is_alive():
                debug_print("EndCall: Send thread still alive after timeout")
        if self.recv_thread:
            self.recv_thread.join(timeout=2.0)
            if self.recv_thread.is_alive():
                debug_print("EndCall: Recv thread still alive after timeout")
        if self.host_accept_thread:
            self.host_accept_thread.join(timeout=2.0)
            if self.host_accept_thread.is_alive():
                debug_print("EndCall: Host accept thread still alive after timeout")
        
        # Clear buffer
        while not self.jitter_buffer.empty():
            try:
                self.jitter_buffer.get_nowait()
            except:
                break
        
        self.peer_address = None
        self.send_thread = None
        self.recv_thread = None
        self.host_accept_thread = None
        debug_print("EndCall: Audio cleanup complete")
        
        # NOTE: Do NOT call on_disconnected() here - let the app handle showing the pop-up
        # on_disconnected() will only be called by monitor thread if PEER disconnects
    
    def cleanup(self):
        """Final cleanup"""
        self.end_call()
        self.audio.terminate()

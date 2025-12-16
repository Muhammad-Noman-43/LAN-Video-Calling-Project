"""
Video Calling Application
- GUI-based peer-to-peer video and audio calling
- HOST: Create a call and wait for someone to join
- JOIN: Connect to someone who is hosting
- Displays both local and remote video feeds
- Encrypted audio and video using Diffie-Hellman key exchange
"""

import tkinter as tk
from tkinter import messagebox
import socket
import threading
import sys
import cv2
from PIL import Image, ImageTk
import time

from audio_engine import AudioHandler
from video_engine import VideoHandler

def debug_print(msg):
    """Print debug messages"""
    print(f"[GUI] {msg}", file=sys.stdout, flush=True)


class VideoCallApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Video Call")
        self.root.geometry("800x600")
        self.root.configure(bg="#1a1a1a")
        
        # Prevent window resize for cleaner layout
        self.root.resizable(False, False)
        
        # Pre-generate DH parameters ONCE at app startup
        debug_print("App: Pre-generating DH parameters...")
        AudioHandler.generate_dh_parameters()
        debug_print("App: DH parameters ready, building UI...")
        
        # Engines
        self.audio_engine = None
        self.video_engine = None
        self.call_active = False
        
        # Video display
        self.local_label = None
        self.remote_label = None
        self.local_photo = None
        self.remote_photo = None
        
        # Create engines
        self.create_new_engines()
        
        # Build UI
        self.build_ui()
        
        # Video update loop
        self.update_video()
        
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
    
    def create_new_engines(self):
        """Create fresh AudioEngine and VideoEngine instances"""
        self.audio_engine = AudioHandler()
        self.audio_engine.on_connected = self.on_connected
        self.audio_engine.on_disconnected = self.on_disconnected
        self.audio_engine.on_error = self.on_error
        
        self.video_engine = VideoHandler()
    
    def build_ui(self):
        """Build modern video calling UI (WhatsApp/Teams style)"""
        # Main container
        main_frame = tk.Frame(self.root, bg="#1a1a1a")
        main_frame.pack(fill="both", expand=True, padx=0, pady=0)
        
        # === HEADER ===
        header = tk.Frame(main_frame, bg="#0d47a1", height=50)
        header.pack(fill="x", padx=0, pady=0)
        
        title_label = tk.Label(header, text="Video Call", font=("Helvetica", 24, "bold"), fg="white", bg="#0d47a1")
        title_label.pack(side="left", padx=20, pady=10)
        
        # Status in header
        self.status_var = tk.StringVar(value="Idle")
        status_label = tk.Label(header, textvariable=self.status_var, font=("Helvetica", 12), fg="#64B5F6", bg="#0d47a1")
        status_label.pack(side="right", padx=20, pady=10)
        
        # === VIDEO FEEDS AREA (Main remote + small local PiP) ===
        video_area = tk.Frame(main_frame, bg="#000000")
        video_area.pack(fill="both", expand=True, padx=0, pady=0)
        
        # Remote video (MAIN - full area)
        remote_frame = tk.Frame(video_area, bg="#000000")
        remote_frame.pack(fill="both", expand=True, side="top")
        
        self.remote_label = tk.Label(remote_frame, bg="#000000")
        self.remote_label.pack(fill="both", expand=True)
        
        # Local video (PiP - small corner overlay)
        # We'll use absolute positioning with a frame overlay
        local_pip_frame = tk.Frame(video_area, bg="#1a1a1a", highlightbackground="#64B5F6", highlightthickness=2)
        local_pip_frame.place(in_=video_area, relx=0.98, rely=0.02, anchor="ne", relwidth=0.25, relheight=0.35)
        
        local_title = tk.Label(local_pip_frame, text="You", font=("Helvetica", 10, "bold"), fg="white", bg="#1a1a1a")
        local_title.pack(side="top", padx=5, pady=3)
        
        self.local_label = tk.Label(local_pip_frame, bg="#000000")
        self.local_label.pack(fill="both", expand=True, padx=2, pady=2)
        
        # === CONTROL PANEL (Bottom) ===
        control_panel = tk.Frame(main_frame, bg="#263238", height=100)
        control_panel.pack(fill="x", padx=0, pady=0)
        
        # Connection section
        connection_frame = tk.Frame(control_panel, bg="#263238")
        connection_frame.pack(fill="x", padx=15, pady=8)
        
        tk.Label(connection_frame, text="Your IP:", font=("Helvetica", 9, "bold"), fg="white", bg="#263238").pack(side="left", padx=5)
        local_ip = self.get_local_ip()
        ip_value = tk.Label(connection_frame, text=local_ip, font=("Helvetica", 9), fg="#64B5F6", bg="#263238")
        ip_value.pack(side="left", padx=5)
        
        # Separator
        separator = tk.Frame(control_panel, bg="#455a64", height=1)
        separator.pack(fill="x", padx=0, pady=5)
        
        # Control buttons section - Host and Join
        buttons_frame = tk.Frame(control_panel, bg="#263238")
        buttons_frame.pack(fill="x", padx=15, pady=8)
        
        # HOST section
        host_label = tk.Label(buttons_frame, text="HOST:", font=("Helvetica", 9, "bold"), fg="white", bg="#263238")
        host_label.pack(side="left", padx=5)
        
        self.host_port_entry = tk.Entry(buttons_frame, width=6, font=("Helvetica", 9))
        self.host_port_entry.insert(0, "5000")
        self.host_port_entry.pack(side="left", padx=2)
        
        self.host_btn = tk.Button(buttons_frame, text="Start", command=self.start_hosting, 
                                   bg="#388E3C", fg="white", font=("Helvetica", 9, "bold"),
                                   padx=12, pady=4, state="normal", cursor="hand2")
        self.host_btn.pack(side="left", padx=5)
        
        # Separator
        sep = tk.Label(buttons_frame, text="|", fg="#64B5F6", bg="#263238", font=("Helvetica", 10))
        sep.pack(side="left", padx=8)
        
        # JOIN section
        join_label = tk.Label(buttons_frame, text="JOIN:", font=("Helvetica", 9, "bold"), fg="white", bg="#263238")
        join_label.pack(side="left", padx=5)
        
        self.host_ip_entry = tk.Entry(buttons_frame, width=11, font=("Helvetica", 9))
        self.host_ip_entry.insert(0, "127.0.0.1")
        self.host_ip_entry.pack(side="left", padx=2)
        
        self.join_port_entry = tk.Entry(buttons_frame, width=6, font=("Helvetica", 9))
        self.join_port_entry.insert(0, "5000")
        self.join_port_entry.pack(side="left", padx=2)
        
        self.join_btn = tk.Button(buttons_frame, text="Join", command=self.join_call,
                                   bg="#1976D2", fg="white", font=("Helvetica", 9, "bold"),
                                   padx=12, pady=4, state="normal", cursor="hand2")
        self.join_btn.pack(side="left", padx=5)
        
        # === CALL CONTROLS (Bottom right - visible when connected) ===
        call_controls = tk.Frame(control_panel, bg="#263238")
        call_controls.pack(fill="x", padx=15, pady=8)
        
        self.end_btn = tk.Button(call_controls, text="🛑 End Call", command=self.end_call,
                                  bg="#D32F2F", fg="white", font=("Helvetica", 10, "bold"),
                                  padx=18, pady=5, state="disabled", cursor="hand2")
        self.end_btn.pack(side="left", padx=5)
        
        self.camera_btn = tk.Button(call_controls, text="📷 Camera ON", command=self.toggle_camera,
                                     bg="#FF9800", fg="white", font=("Helvetica", 9, "bold"),
                                     padx=12, pady=5, state="disabled", cursor="hand2")
        self.camera_btn.pack(side="left", padx=5)
        
        self.audio_btn = tk.Button(call_controls, text="🔊 Audio ON", command=self.toggle_audio,
                                    bg="#FFC107", fg="black", font=("Helvetica", 9, "bold"),
                                    padx=12, pady=5, state="disabled", cursor="hand2")
        self.audio_btn.pack(side="left", padx=5)
    
    def get_local_ip(self):
        """Get local IP address"""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except:
            return "127.0.0.1"
    
    def set_status(self, text):
        """Update status label"""
        self.status_var.set(text)
        self.root.update()
    
    def disable_setup_buttons(self):
        """Disable HOST and JOIN buttons"""
        self.host_btn.config(state="disabled")
        self.join_btn.config(state="disabled")
        self.host_port_entry.config(state="disabled")
        self.host_ip_entry.config(state="disabled")
        self.join_port_entry.config(state="disabled")
    
    def enable_setup_buttons(self):
        """Enable HOST and JOIN buttons"""
        self.host_btn.config(state="normal")
        self.join_btn.config(state="normal")
        self.host_port_entry.config(state="normal")
        self.host_ip_entry.config(state="normal")
        self.join_port_entry.config(state="normal")
    
    def enable_call_controls(self):
        """Enable call control buttons"""
        self.end_btn.config(state="normal")
        self.camera_btn.config(state="normal")
        self.audio_btn.config(state="normal")
    
    def disable_call_controls(self):
        """Disable call control buttons"""
        self.end_btn.config(state="disabled")
        self.camera_btn.config(state="disabled")
        self.audio_btn.config(state="disabled")
        
        # Reset button states
        self.camera_btn.config(text="📷 Camera ON", bg="#FF9800")
        self.audio_btn.config(text="🔊 Audio ON", bg="#FFC107")
    
    def start_hosting(self):
        """Start hosting a call"""
        try:
            port = int(self.host_port_entry.get())
        except:
            messagebox.showerror("Error", "Invalid port number")
            return
        
        debug_print(f"Starting to host on port {port}")
        self.set_status(f"Waiting for peer on port {port}...")
        self.disable_setup_buttons()
        
        # Run hosting in background thread to prevent UI hang
        thread = threading.Thread(target=self._do_host, args=(port,), daemon=True)
        thread.start()
    
    def _do_host(self, port):
        """Start hosting in background thread"""
        success = self.audio_engine.host_call(port)
        if not success:
            debug_print("Failed to host")
            self.root.after(0, lambda: self.set_status("Failed to host"))
            self.root.after(0, self.enable_setup_buttons)
    
    def join_call(self):
        """Join a call"""
        host_ip = self.host_ip_entry.get().strip()
        
        try:
            port = int(self.join_port_entry.get())
        except:
            messagebox.showerror("Error", "Invalid port number")
            return
        
        if not host_ip:
            messagebox.showerror("Error", "Enter host IP address")
            return
        
        debug_print(f"Joining call at {host_ip}:{port}")
        self.set_status(f"Connecting to {host_ip}:{port}...")
        self.disable_setup_buttons()
        
        thread = threading.Thread(target=self._do_join, args=(host_ip, port), daemon=True)
        thread.start()
    
    def _do_join(self, host_ip, port):
        """Join call in background thread"""
        debug_print(f"_do_join thread started")
        success = self.audio_engine.join_call(host_ip, port)
        if not success:
            debug_print("Failed to connect")
            self.root.after(0, lambda: self.set_status("Failed to connect"))
            self.root.after(0, self.enable_setup_buttons)
    
    def end_call(self):
        """End the current call"""
        if not self.call_active:
            debug_print("App: Call already ended")
            return
        
        debug_print("App: Ending call...")
        
        # Run cleanup in background to prevent UI hang
        thread = threading.Thread(target=self._do_end_call, daemon=True)
        thread.start()
    
    def _do_end_call(self):
        """End call in background thread"""
        # Stop video first
        if self.video_engine:
            try:
                self.video_engine.stop_video()
            except Exception as e:
                debug_print(f"App: Video cleanup error: {e}")
        
        # Stop audio second
        if self.audio_engine:
            try:
                self.audio_engine.end_call()
            except Exception as e:
                debug_print(f"App: Audio cleanup error: {e}")
        
        # Small delay to allow cleanup
        time.sleep(0.5)
        
        # Update UI on main thread
        self.root.after(0, self._update_ui_after_call_end)
    
    def _update_ui_after_call_end(self):
        """Update UI after call ends (runs on main thread)"""
        # Only update if call was actually active
        if not self.call_active:
            debug_print("App: Call already ended, skipping UI update")
            return
        
        # Reset engines
        self.call_active = False
        self.create_new_engines()
        self.set_status("Idle")
        self.enable_setup_buttons()
        self.disable_call_controls()
        
        # Clear video displays
        self.local_label.config(image="")
        self.remote_label.config(image="")
        
        # Show pop-up that call was ended by us
        messagebox.showinfo("Call Ended", "The call has been ended.")
        
        debug_print("App: Call ended successfully")
    
    def toggle_camera(self):
        """Toggle camera on/off"""
        if self.video_engine:
            camera_off = self.video_engine.toggle_camera()
            if camera_off:
                self.camera_btn.config(text="📷 Camera OFF", bg="#555555")
            else:
                self.camera_btn.config(text="📷 Camera ON", bg="#FF9800")
    
    def toggle_audio(self):
        """Toggle audio/microphone on/off"""
        if self.audio_engine:
            audio_off = self.audio_engine.toggle_mute()
            if audio_off:
                self.audio_btn.config(text="🔇 Audio OFF", bg="#555555")
            else:
                self.audio_btn.config(text="🔊 Audio ON", bg="#FFC107")
    
    def on_connected(self, peer_ip):
        """Called when connection is established"""
        self.root.after(0, lambda: self._on_connected_ui(peer_ip))
    
    def _on_connected_ui(self, peer_ip):
        """Update UI when connected"""
        self.call_active = True
        self.set_status(f"Connected to {peer_ip}")
        self.enable_call_controls()
        
        # Set encryption key for video engine from audio engine
        if self.audio_engine.cipher_key:
            self.video_engine.set_encryption_key(self.audio_engine.cipher_key)
            debug_print(f"App: Video encryption key set (length: {len(self.audio_engine.cipher_key)} bytes)")
        else:
            debug_print(f"App: WARNING - No encryption key available for video")
        
        # Bind video to port (audio_port + 1)
        audio_port = self.audio_engine.local_udp_port if self.audio_engine.local_udp_port else 5000
        video_port = audio_port + 1
        
        # Bind video socket
        if self.video_engine.bind_socket(video_port):
            debug_print(f"App: Video socket bound to port {video_port}")
            
            # Get peer's audio port from the stored peer_address
            if self.audio_engine.peer_address:
                peer_video_port = self.audio_engine.peer_address[1] + 1
                debug_print(f"App: Using peer's audio port {self.audio_engine.peer_address[1]} for calculating video port {peer_video_port}")
            else:
                peer_video_port = audio_port + 1
                debug_print(f"App: No peer_address yet, using calculated port {peer_video_port}")
            
            self.video_engine.set_peer_address(peer_ip, peer_video_port)
            debug_print(f"App: Peer video address set to {peer_ip}:{peer_video_port}")
            
            # Small delay to ensure sockets are ready
            time.sleep(0.1)
            
            # Start video streams
            self.video_engine.start_video()
            debug_print(f"App: Video streams started")
        else:
            debug_print("Failed to bind video socket")
            self.set_status("Video socket error")
    
    def on_disconnected(self):
        """Called when PEER disconnects (not when we end the call)"""
        # Only trigger show disconnect popup if call is still active
        if self.call_active:
            self.root.after(0, self._show_disconnect_popup)
        else:
            debug_print("App: on_disconnected called but call already ended")
    
    def _show_disconnect_popup(self):
        """Show disconnect notification when peer ends call"""
        debug_print("App: Showing peer disconnect popup")
        messagebox.showinfo("Call Ended", "The call has been ended by the other person.")
        
        # End the call on our side (cleanup)
        if self.call_active:
            self.end_call()
    
    def on_error(self, error):
        """Called when an error occurs"""
        self.root.after(0, lambda: self._on_error_ui(error))
    
    def _on_error_ui(self, error):
        """Update UI on error"""
        self.set_status(f"Error: {error}")
        self.enable_setup_buttons()
        self.disable_call_controls()
    
    def update_video(self):
        """Update video frames in UI (runs continuously)"""
        try:
            # Update local video from camera (thread-safe access)
            local_frame = self.video_engine.get_local_frame()
            if local_frame is not None:
                # Flip for mirror effect
                frame = cv2.flip(local_frame, 1)
                self._display_frame(frame, self.local_label)
            
            # Update remote video from buffer
            remote_frame = self.video_engine.get_remote_frame()
            if remote_frame is not None:
                self._display_frame(remote_frame, self.remote_label)
        
        except Exception as e:
            debug_print(f"Video update error: {e}")
        
        # Schedule next update - poll frequently for responsiveness
        self.root.after(33, self.update_video)
    
    def _display_frame(self, cv_frame, label):
        """Convert OpenCV frame to PhotoImage and display"""
        try:
            # Convert BGR to RGB
            frame_rgb = cv2.cvtColor(cv_frame, cv2.COLOR_BGR2RGB)
            
            # Convert to PIL Image
            image = Image.fromarray(frame_rgb)
            
            # Convert to PhotoImage
            photo = ImageTk.PhotoImage(image)
            
            # Update label
            label.config(image=photo)
            label.image = photo  # Keep reference
        
        except Exception as e:
            debug_print(f"Frame display error: {e}")
    
    def on_close(self):
        """Handle window close"""
        if self.audio_engine:
            self.audio_engine.cleanup()
        if self.video_engine:
            self.video_engine.cleanup()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = VideoCallApp(root)
    root.mainloop()

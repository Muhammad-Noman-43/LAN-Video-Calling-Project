# Video Calling Application

A secure peer-to-peer video calling application with end-to-end encryption.

## Features

- **Peer-to-Peer Video Calling**: HOST mode to accept calls, JOIN mode to connect to a host
- **Encrypted Communication**:
  - Diffie-Hellman 2048-bit key exchange for secure key negotiation
  - AES-256-GCM encryption on all audio and video frames
- **Full-Duplex Communication**: Talk and listen simultaneously
- **Video Feeds**: Displays both local (You) and remote (Caller) video streams side-by-side
- **Audio Control**: Toggle audio/microphone on/off
- **Camera Control**: Toggle camera on/off
- **Echo Elimination**: Jitter buffer and noise gate for clean audio
- **Modern UI**: Professional video calling interface with intuitive controls

## Installation

### Requirements

- Python 3.7+
- Webcam and microphone

### Setup

1. **Install Dependencies**:

   ```bash
   pip install -r requirements.txt
   ```

   Or manually install:

   ```bash
   pip install pyaudio opencv-python Pillow cryptography numpy
   ```

   **Note**: On Windows, if PyAudio installation fails, you may need to install it via:

   ```bash
   pip install --upgrade pyaudio
   ```

   Or download a pre-built wheel from: https://www.lfd.uci.edu/~gohlke/pythonlibs/#pyaudio

2. **Verify Installation**:
   - Check your camera/webcam is working
   - Check your microphone is working
   - Ensure ports 5000 and 5001 are available (or you can use different ports)

## Usage

### Starting the Application

```bash
python app.py
```

The UI will display:

- Video feeds area (large, center of screen)
- Control panel (bottom with connection and call controls)

### Making a Call

#### As HOST (accepting calls):

1. Look at your IP address displayed in the app (e.g., "192.168.1.100")
2. Enter a port number (default: 5000) or keep the default
3. Click **"Start"** button in the HOST section
4. Wait for the peer to join (status will show "Waiting for peer on port 5000...")
5. Once peer connects, the call is live and video will start

#### As JOINER (calling someone):

1. Get the HOST's IP address from them (displayed in their app)
2. Enter the HOST's IP address in the IP field
3. Enter the port they're using (default: 5000)
4. Click **"Join"** button
5. Once connected, video call will start

### During a Call

**Video Feeds**:

- Left side: "You" - Your local camera feed (mirrored)
- Right side: "Caller" - Remote peer's video feed

**Controls**:

- **📷 Camera ON/OFF**: Toggle your camera on/off (turns camera feed dark if off)
- **🔊 Audio ON/OFF**: Toggle your microphone on/off
- **End Call**: Disconnect and return to idle state

### Ending a Call

Click **"End Call"** button to:

- Disconnect from the peer
- Stop video and audio streams
- Return to idle state
- Reset all buttons for new connections

## Architecture

### File Structure

```
Video Calling/
├── app.py                 # Main GUI application
├── audio_engine.py        # Audio capture, streaming, and encryption
├── video_engine.py        # Video capture, streaming, and encryption
├── requirements.txt       # Python dependencies
└── README.md             # This file
```

### How It Works

1. **Connection Setup**:

   - HOST listens on TCP port (e.g., 5000)
   - JOINER connects via TCP
   - Diffie-Hellman key exchange happens over TCP

2. **Key Exchange** (Audio Engine only):

   - HOST sends DH parameters first
   - JOINER computes shared secret with same parameters
   - Both derive the same 256-bit AES key

3. **Audio Streaming**:

   - Separate UDP port for audio (TCP port + 0)
   - Raw audio frames encrypted with AES-256-GCM
   - Noise gate suppresses background noise
   - Jitter buffer smooth playback

4. **Video Streaming**:

   - Separate UDP port for video (TCP port + 1)
   - Video frames compressed with JPEG
   - Encrypted with same AES-256-GCM key as audio
   - Display at 15 FPS (configurable)

5. **Encryption Details**:
   - **Key Derivation**: HKDF-SHA256 from DH shared secret → 32-byte key
   - **Encryption Mode**: AES-256-GCM (authenticated encryption)
   - **Nonce**: 12-byte counter per packet
   - **Overhead**: 12 bytes per frame for GCM authentication tag

## Network Ports

- **Audio**: Uses audio_port (default 5000)
- **Video**: Uses audio_port + 1 (default 5001)
- Both UDP for real-time streaming

If you need custom ports, edit the default port (5000) in the app or use command line args.

## Troubleshooting

### Camera Not Working

- Check if your camera is available: `cv2.VideoCapture(0)`
- Try unplugging/replugging the camera
- Restart the application
- Check if another app is using the camera

### Microphone Not Working

- Verify microphone is set as default in system settings
- Check if another app is using the microphone
- Restart the application

### Connection Fails

- Verify both peers can reach each other (check firewall)
- Ensure ports 5000 and 5001 are not blocked
- Check that the IP address is correct (use "ipconfig" on Windows)
- Try localhost (127.0.0.1) for testing on same machine
- Ensure both applications are running before attempting connection

### Encryption Errors

- The application will display "Error: [message]"
- This usually means decryption failed (packet corruption)
- Try reconnecting with "End Call" and re-establishing

### Slow Video

- Reduce JPEG quality in video_engine.py (line 14: JPEG_QUALITY)
- Lower frame rate (line 13: FRAME_RATE)
- Reduce video resolution (lines 11-12: FRAME_WIDTH, FRAME_HEIGHT)

## Security Notes

- **End-to-End Encryption**: All audio and video is encrypted on sender's device, decrypted only on receiver's device
- **No Key Transmission**: The encryption key is never transmitted - derived independently by both peers from DH shared secret
- **2048-bit Diffie-Hellman**: Provides secure key negotiation against eavesdropping
- **AES-256-GCM**: Provides confidentiality and authentication (detects tampering)

## Performance

**Typical Usage**:

- CPU: ~5-10% per stream (audio + video)
- Memory: ~50-100 MB
- Bandwidth: ~500 Kbps audio + 1-2 Mbps video (depends on resolution/FPS)
- Latency: ~100-200ms end-to-end (varies with network)

**Tested On**:

- Windows 10/11
- Python 3.8+
- 1080p cameras at 15 FPS
- Gigabit ethernet and WiFi

## Known Limitations

- Occasional connection failures on first try (retry by pressing "Start" or "Join" again)
- No NAT traversal (both peers must be on same network or use port forwarding)
- Camera frame rate limited to improve encryption/network performance
- Video resolution limited to 320x240 for lower bandwidth usage (can be increased)

## Future Enhancements

- [ ] Screen sharing support
- [ ] Recording calls
- [ ] Contact list / recent calls
- [ ] Call history
- [ ] Bandwidth throttling
- [ ] Better error recovery
- [ ] Multiple participant support
- [ ] NAT/STUN support for internet calls

## License

This project is for educational purposes. Feel free to modify and use for learning.

## Author

Created for Information Security Semester Project - Video Calling

## Support

For issues or questions:

1. Check the troubleshooting section above
2. Review debug output in console (prefixed with [AUDIO], [VIDEO], [GUI])
3. Verify all dependencies are installed
4. Test with both peers on localhost (127.0.0.1) first

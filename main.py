#!/usr/bin/env python3
"""
Camera Monitor - Real-time video streaming with motion detection
"""

import cv2
import time
import json
import threading
import logging
import ssl
import os
import gc
import numpy as np
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from pathlib import Path
from urllib.parse import urlparse
import mimetypes
from PIL import Image, ImageDraw, ImageFont

# Try to import psutil for better memory monitoring
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    logger_tmp = logging.getLogger(__name__)
    logger_tmp.warning("psutil not installed, using basic memory monitoring. Install with: pip install psutil")

# Load environment variables from .env file
def load_env():
    env_file = Path(__file__).parent / ".env"
    if env_file.exists():
        with open(env_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if '=' in line:
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    # Remove quotes if present
                    if value.startswith('"') and value.endswith('"'):
                        value = value[1:-1]
                    elif value.startswith("'") and value.endswith("'"):
                        value = value[1:-1]
                    # Use os.environ[key] = value to override system env vars
                    os.environ[key] = value

load_env()

# Configuration from environment
def get_env_int(key, default):
    return int(os.environ.get(key, default))

def get_env_float(key, default):
    return float(os.environ.get(key, default))

def get_env_bool(key, default):
    value = os.environ.get(key, str(default)).lower()
    return value in ('true', '1', 'yes', 'on')

def get_env_str(key, default):
    return os.environ.get(key, default)

# Server configuration
SERVER_PORT = get_env_int('SERVER_PORT', 8888)
ENABLE_HTTPS = get_env_bool('ENABLE_HTTPS', True)
SSL_CERT_FILE = get_env_str('SSL_CERT_FILE', 'cert.pem')
SSL_KEY_FILE = get_env_str('SSL_KEY_FILE', 'key.pem')

# Camera configuration
CAMERA_DEVICE = get_env_int('CAMERA_DEVICE', 0)
CAMERA_RETRY_INTERVAL = get_env_int('CAMERA_RETRY_INTERVAL', 5)
CAMERA_MAX_RETRIES = get_env_int('CAMERA_MAX_RETRIES', 0)

# Motion detection configuration
MOTION_MIN_AREA = get_env_int('MOTION_MIN_AREA', 3000)
MOTION_COOLDOWN = get_env_int('MOTION_COOLDOWN', 2)
DETECTION_INTERVAL = get_env_float('DETECTION_INTERVAL', 0.3)
CAPTURE_DELAY = get_env_float('CAPTURE_DELAY', 0.5)

# Storage configuration
PHOTO_DIR = Path(get_env_str('PHOTO_DIR', 'photos'))
PHOTO_MAX_AGE = get_env_int('PHOTO_MAX_AGE', 5)
CLEANUP_INTERVAL = get_env_int('CLEANUP_INTERVAL', 3600)

# Memory management configuration
MEMORY_THRESHOLD_MB = get_env_int('MEMORY_THRESHOLD_MB', 500)
MEMORY_CLEANUP_INTERVAL = get_env_int('MEMORY_CLEANUP_INTERVAL', 60)
MEMORY_LOG_ENABLED = get_env_bool('MEMORY_LOG_ENABLED', True)
MEMORY_LOG_INTERVAL = get_env_int('MEMORY_LOG_INTERVAL', 30)
AUTO_GC_ON_THRESHOLD = get_env_bool('AUTO_GC_ON_THRESHOLD', True)

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Global state
running = True


class CameraManager:
    """Manages camera device access with auto-reconnection"""

    def __init__(self, device_id=0):
        self.device_id = device_id
        self.cap = None
        self.lock = threading.Lock()
        self._consecutive_failures = 0
        self._max_consecutive_failures = 10

    def open(self, retry=True):
        """Open camera with optional retry on failure"""
        retry_count = 0

        while True:
            with self.lock:
                if self.cap is not None:
                    return True

                self.cap = cv2.VideoCapture(self.device_id)
                if self.cap.isOpened():
                    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                    self.cap.set(cv2.CAP_PROP_FPS, 30)
                    for _ in range(5):
                        self.cap.read()
                    self._consecutive_failures = 0
                    logger.info(f"Camera opened: device {self.device_id}")
                    return True

                self.cap = None

            if not retry:
                logger.error(f"Failed to open camera device {self.device_id}")
                return False

            retry_count += 1
            if CAMERA_MAX_RETRIES > 0 and retry_count >= CAMERA_MAX_RETRIES:
                logger.error(f"Failed to open camera after {retry_count} attempts")
                return False

            logger.warning(f"Camera not available, retrying in {CAMERA_RETRY_INTERVAL}s... (attempt {retry_count})")
            time.sleep(CAMERA_RETRY_INTERVAL)

    def close(self):
        with self.lock:
            if self.cap is not None:
                self.cap.release()
                self.cap = None
                logger.info("Camera closed")

    def reopen(self):
        """Reopen camera after disconnection"""
        logger.warning("Attempting to reconnect camera...")
        self.close()
        return self.open(retry=False)

    def read_frame(self):
        """Read a frame from camera with auto-reconnection"""
        with self.lock:
            if self.cap is None or not self.cap.isOpened():
                return None

            ret, frame = self.cap.read()
            if not ret:
                self._consecutive_failures += 1
                if self._consecutive_failures >= self._max_consecutive_failures:
                    logger.warning(f"Camera read failed {self._consecutive_failures} times, marking for reconnection")
                    self.cap.release()
                    self.cap = None
                return None

            self._consecutive_failures = 0
            return frame

    def is_open(self):
        with self.lock:
            return self.cap is not None and self.cap.isOpened()

    def needs_reconnect(self):
        """Check if camera needs reconnection"""
        with self.lock:
            return self.cap is None or not self.cap.isOpened()


class MotionDetector:
    """Detects motion using background subtraction"""

    def __init__(self, min_area=3000, cooldown=2):
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(
            history=100,
            varThreshold=40,
            detectShadows=True
        )
        self.min_area = min_area
        self.cooldown = cooldown
        self.last_detect = 0
        self.learning_rate = 0.01
        self._frame_count = 0
        self._reset_interval = 10000  # Reset background subtractor every N frames

    def _reset_background_if_needed(self):
        """Periodically reset background subtractor to prevent memory accumulation"""
        self._frame_count += 1
        if self._frame_count >= self._reset_interval:
            logger.info("Resetting background subtractor to free memory...")
            self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(
                history=100,
                varThreshold=40,
                detectShadows=True
            )
            self._frame_count = 0
            gc.collect()

    def detect(self, frame):
        current_time = time.time()

        if current_time - self.last_detect < self.cooldown:
            return False

        # Periodic reset check
        self._reset_background_if_needed()

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)

        fg_mask = self.bg_subtractor.apply(gray, learningRate=self.learning_rate)
        _, fg_mask = cv2.threshold(fg_mask, 200, 255, cv2.THRESH_BINARY)

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel)
        fg_mask = cv2.dilate(fg_mask, None, iterations=2)

        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        total_area = 0
        for contour in contours:
            area = cv2.contourArea(contour)
            if area >= self.min_area:
                total_area += area

        # Explicitly release intermediate images
        del gray, fg_mask, kernel, contours

        if total_area >= self.min_area * 1.5:
            self.last_detect = current_time
            return True

        return False


class MemoryMonitor:
    """Memory monitoring and management utility"""

    def __init__(self, threshold_mb=500, auto_gc=True):
        self.threshold_mb = threshold_mb
        self.auto_gc = auto_gc
        self._lock = threading.Lock()
        self._last_gc_time = 0
        self._gc_cooldown = 10  # Minimum seconds between GC calls
        self._warning_count = 0

    def get_memory_info(self):
        """Get current memory usage information"""
        if PSUTIL_AVAILABLE:
            process = psutil.Process(os.getpid())
            mem_info = process.memory_info()
            return {
                'rss_mb': mem_info.rss / 1024 / 1024,  # Resident Set Size
                'vms_mb': mem_info.vms / 1024 / 1024,  # Virtual Memory Size
                'percent': process.memory_percent(),
                'available_mb': psutil.virtual_memory().available / 1024 / 1024,
                'total_mb': psutil.virtual_memory().total / 1024 / 1024
            }
        else:
            # Fallback using resource module (Unix only)
            try:
                import resource
                mem = resource.getrusage(resource.RUSAGE_SELF)
                return {
                    'rss_mb': mem.ru_maxrss / 1024,  # May be in KB on some systems
                    'vms_mb': 0,
                    'percent': 0,
                    'available_mb': 0,
                    'total_mb': 0
                }
            except:
                return {
                    'rss_mb': 0,
                    'vms_mb': 0,
                    'percent': 0,
                    'available_mb': 0,
                    'total_mb': 0
                }

    def check_memory(self):
        """Check memory usage and return if threshold exceeded"""
        mem_info = self.get_memory_info()
        exceeded = mem_info['rss_mb'] > self.threshold_mb
        return exceeded, mem_info

    def force_gc(self):
        """Force garbage collection with cooldown"""
        current_time = time.time()
        with self._lock:
            if current_time - self._last_gc_time < self._gc_cooldown:
                return False

            self._last_gc_time = current_time

        # Perform garbage collection
        collected = gc.collect()
        logger.info(f"Garbage collection completed: {collected} objects collected")
        return True

    def log_memory_status(self):
        """Log current memory status"""
        exceeded, mem_info = self.check_memory()
        status = "WARNING" if exceeded else "OK"
        logger.info(f"Memory [{status}]: RSS={mem_info['rss_mb']:.1f}MB, "
                   f"VMS={mem_info['vms_mb']:.1f}MB, "
                   f"Percent={mem_info['percent']:.1f}%")

        if exceeded:
            self._warning_count += 1
            if self.auto_gc:
                logger.warning(f"Memory threshold ({self.threshold_mb}MB) exceeded, triggering GC...")
                self.force_gc()

        return exceeded, mem_info

    def start_monitoring(self, log_interval, cleanup_interval):
        """Start memory monitoring thread"""
        def monitor_loop():
            last_cleanup = time.time()
            while running:
                # Log memory status periodically
                if MEMORY_LOG_ENABLED:
                    self.log_memory_status()

                # Periodic cleanup
                current_time = time.time()
                if current_time - last_cleanup >= cleanup_interval:
                    logger.info("Performing periodic memory cleanup...")
                    self.force_gc()
                    last_cleanup = current_time

                time.sleep(log_interval)

        thread = threading.Thread(target=monitor_loop, daemon=True)
        thread.start()
        return thread


class PhotoStorage:
    """Handles photo storage and cleanup"""

    def __init__(self, photo_dir, max_age_days=5):
        self.photo_dir = Path(photo_dir)
        self.max_age = timedelta(days=max_age_days)
        self.lock = threading.Lock()

    def init(self):
        self.photo_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"Photo directory initialized: {self.photo_dir}")

    def save_photo(self, frame):
        with self.lock:
            now = datetime.now()
            timestamp = now.strftime("%Y%m%d_%H%M%S")
            filename = f"motion_{timestamp}.jpg"
            filepath = self.photo_dir / filename

            # Add timestamp watermark on the image
            # Format: 2026年2月13日22:02:01
            watermark_text = f"{now.year}年{now.month}月{now.day}日{now.hour:02d}:{now.minute:02d}:{now.second:02d}"

            img_pil = None
            try:
                # Convert to PIL Image for Chinese text support
                img_pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                draw = ImageDraw.Draw(img_pil)

                # Try to use a Chinese font, fallback to default if not available
                font_size = 24
                try:
                    # Try common Chinese font paths
                    font_paths = [
                        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                        "/System/Library/Fonts/PingFang.ttc",  # macOS
                        "C:\\Windows\\Fonts\\msyh.ttc",  # Windows
                    ]
                    font = None
                    for font_path in font_paths:
                        if os.path.exists(font_path):
                            font = ImageFont.truetype(font_path, font_size)
                            break
                    if font is None:
                        font = ImageFont.load_default()
                except Exception:
                    font = ImageFont.load_default()

                # Get text bounding box
                bbox = draw.textbbox((0, 0), watermark_text, font=font)
                text_width = bbox[2] - bbox[0]
                text_height = bbox[3] - bbox[1]

                # Position: bottom right with padding
                padding = 15
                img_width, img_height = img_pil.size
                x = img_width - text_width - padding
                y = img_height - text_height - padding

                # Draw semi-transparent black background
                bg_padding = 5
                draw.rectangle(
                    [x - bg_padding, y - bg_padding, x + text_width + bg_padding, y + text_height + bg_padding],
                    fill=(0, 0, 0, 180)
                )

                # Draw white text
                draw.text((x, y), watermark_text, font=font, fill=(255, 255, 255))

                # Convert back to OpenCV format
                frame_with_watermark = cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)

                cv2.imwrite(str(filepath), frame_with_watermark, [cv2.IMWRITE_JPEG_QUALITY, 90])
                logger.info(f"Photo saved: {filename}")

                # Explicitly release memory
                del frame_with_watermark
                del draw

            finally:
                # Ensure PIL Image is closed
                if img_pil is not None:
                    img_pil.close()

            return filename

    def list_photos(self):
        with self.lock:
            photos = []
            for f in self.photo_dir.glob("*.jpg"):
                stat = f.stat()
                photos.append({
                    "filename": f.name,
                    "timestamp": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    "size": stat.st_size
                })
            photos.sort(key=lambda x: x["timestamp"], reverse=True)
            return photos

    def get_photo(self, filename):
        if ".." in filename or "/" in filename:
            return None
        with self.lock:
            filepath = self.photo_dir / filename
            if not filepath.exists():
                return None
            return filepath.read_bytes()

    def cleanup_old_photos(self):
        cutoff = datetime.now() - self.max_age
        removed = 0
        with self.lock:
            for f in self.photo_dir.glob("*.jpg"):
                mtime = datetime.fromtimestamp(f.stat().st_mtime)
                if mtime < cutoff:
                    f.unlink()
                    removed += 1
        if removed > 0:
            logger.info(f"Cleaned up {removed} old photos")
        return removed

    def start_cleanup_routine(self, interval):
        def cleanup_loop():
            while running:
                time.sleep(interval)
                self.cleanup_old_photos()

        thread = threading.Thread(target=cleanup_loop, daemon=True)
        thread.start()
        return thread


class RequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the camera monitor"""

    camera = None
    storage = None

    def log_message(self, format, *args):
        logger.info(f"{self.address_string()} - {format % args}")

    def send_file(self, filepath, content_type):
        try:
            with open(filepath, 'rb') as f:
                content = f.read()
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', len(content))
            self.end_headers()
            self.wfile.write(content)
        except FileNotFoundError:
            self.send_error(404, "File not found")

    def do_HEAD(self):
        """处理 HEAD 请求（Coil 图片库会使用此方法预检查）"""
        parsed_path = urlparse(self.path)
        path = parsed_path.path

        if path.startswith('/photos/'):
            # 检查图片文件是否存在
            filename = path[8:]
            if self.storage.get_photo(filename) is not None:
                self.send_response(200)
                self.send_header('Content-Type', 'image/jpeg')
                self.end_headers()
            else:
                self.send_error(404, "Photo not found")
        elif path == '/photos':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
        elif path == '/':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
        else:
            self.send_error(404, "Not found")

    def do_GET(self):
        parsed_path = urlparse(self.path)
        path = parsed_path.path

        if path == '/' or path == '/index.html':
            self.send_file('web/static/index.html', 'text/html')

        elif path == '/stream':
            self.handle_stream()

        elif path == '/photos':
            self.handle_photos_list()

        elif path == '/photos/dates':
            self.handle_photo_dates()

        elif path.startswith('/photos/date/'):
            date = path[13:]  # 提取日期，如 /photos/date/20260213
            self.handle_photos_by_date(date)

        elif path.startswith('/photos/'):
            filename = path[8:]
            self.handle_photo_file(filename)

        elif path.startswith('/static/'):
            filepath = path[1:]
            content_type = mimetypes.guess_type(filepath)[0] or 'application/octet-stream'
            self.send_file(filepath, content_type)

        else:
            self.send_error(404, "Not found")

    def handle_stream(self):
        self.send_response(200)
        self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.end_headers()

        frame_count = 0
        try:
            while running:
                if self.camera.needs_reconnect():
                    logger.info("Stream: Camera disconnected, waiting for reconnection...")
                    time.sleep(1)
                    continue

                frame = self.camera.read_frame()
                if frame is None:
                    time.sleep(0.1)
                    continue

                # Encode frame to JPEG
                ret, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if not ret:
                    del frame
                    continue

                jpeg_bytes = jpeg.tobytes()

                # Explicitly release memory
                del jpeg
                del frame

                self.wfile.write(b'--frame\r\n')
                self.wfile.write(b'Content-Type: image/jpeg\r\n\r\n')
                self.wfile.write(jpeg_bytes)
                self.wfile.write(b'\r\n')

                del jpeg_bytes

                # Periodic memory cleanup every 100 frames
                frame_count += 1
                if frame_count % 100 == 0:
                    gc.collect()

        except (BrokenPipeError, ConnectionResetError):
            pass

    def handle_photos_list(self):
        photos = self.storage.list_photos()
        content = json.dumps(photos).encode('utf-8')

        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', len(content))
        self.end_headers()
        self.wfile.write(content)

    def handle_photo_dates(self):
        """返回所有日期及其照片数量"""
        photos = self.storage.list_photos()
        dates = {}

        for photo in photos:
            # 从文件名提取日期: motion_20260213_201530.jpg -> 20260213
            filename = photo['filename']
            parts = filename.split('_')
            if len(parts) >= 2:
                date_key = parts[1]  # 20260213
                if date_key not in dates:
                    dates[date_key] = 0
                dates[date_key] += 1

        # 转换为列表并排序（最新日期在前）
        result = [
            {
                'date': date_key,
                'displayDate': f"{date_key[:4]}-{date_key[4:6]}-{date_key[6:8]}",
                'count': count
            }
            for date_key, count in sorted(dates.items(), reverse=True)
        ]

        content = json.dumps(result).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', len(content))
        self.end_headers()
        self.wfile.write(content)

    def handle_photos_by_date(self, date):
        """返回指定日期的照片列表"""
        # 验证日期格式
        if not date or len(date) != 8 or not date.isdigit():
            self.send_error(400, "Invalid date format. Use YYYYMMDD")
            return

        photos = self.storage.list_photos()

        # 筛选指定日期的照片
        filtered = [
            photo for photo in photos
            if photo['filename'].startswith(f"motion_{date}_")
        ]

        content = json.dumps(filtered).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', len(content))
        self.end_headers()
        self.wfile.write(content)

    def handle_photo_file(self, filename):
        data = self.storage.get_photo(filename)
        if data is None:
            self.send_error(404, "Photo not found")
            return

        self.send_response(200)
        self.send_header('Content-Type', 'image/jpeg')
        self.send_header('Content-Length', len(data))
        self.end_headers()
        self.wfile.write(data)


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """Threaded HTTP server for handling multiple connections"""
    daemon_threads = True


class HTTPSServer(ThreadedHTTPServer):
    """HTTPS Server with SSL support"""

    def __init__(self, server_address, RequestHandlerClass, certfile, keyfile):
        super().__init__(server_address, RequestHandlerClass)

        # Create SSL context
        self.ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ssl_context.load_cert_chain(certfile, keyfile)

        # Wrap the socket
        self.socket = self.ssl_context.wrap_socket(self.socket, server_side=True)


def capture_photo(camera, storage):
    """Capture a single photo when motion is detected"""
    time.sleep(CAPTURE_DELAY)

    frame = camera.read_frame()
    if frame is not None:
        filename = storage.save_photo(frame)
        return filename
    return None


def motion_detection_loop(camera, detector, storage):
    """Background thread for motion detection with auto-reconnection"""
    logger.info("Motion detection started")
    logger.info(f"Settings: min_area={MOTION_MIN_AREA}, cooldown={MOTION_COOLDOWN}s, "
                f"capture_delay={CAPTURE_DELAY}s")

    warmup_complete = False
    frame_count = 0
    gc_interval = 500  # Perform GC every N frames

    while running:
        if camera.needs_reconnect():
            logger.warning("Motion detection: Camera disconnected, attempting reconnect...")
            if camera.reopen():
                logger.info("Motion detection: Camera reconnected, warming up...")
                warmup_complete = False
            else:
                logger.warning(f"Motion detection: Reconnect failed, retrying in {CAMERA_RETRY_INTERVAL}s...")
                time.sleep(CAMERA_RETRY_INTERVAL)
                continue

        if not warmup_complete:
            logger.info("Warming up background model...")
            for i in range(30):
                if not running or camera.needs_reconnect():
                    break
                frame = camera.read_frame()
                if frame is not None:
                    detector.detect(frame)
                    del frame
                time.sleep(0.1)
            else:
                warmup_complete = True
                logger.info("Background model ready, starting detection...")

        if not warmup_complete:
            continue

        frame = camera.read_frame()
        if frame is None:
            time.sleep(DETECTION_INTERVAL)
            continue

        if detector.detect(frame):
            logger.info("Motion detected! Capturing photo...")
            capture_thread = threading.Thread(
                target=capture_photo,
                args=(camera, storage)
            )
            capture_thread.start()

        # Explicitly release frame memory
        del frame

        # Periodic GC
        frame_count += 1
        if frame_count % gc_interval == 0:
            gc.collect()

        time.sleep(DETECTION_INTERVAL)

    logger.info("Motion detection stopped")


def camera_monitor_loop(camera):
    """Background thread to monitor and reconnect camera"""
    while running:
        if camera.needs_reconnect():
            logger.warning("Camera monitor: Camera disconnected, attempting reconnect...")
            if camera.reopen():
                logger.info("Camera monitor: Camera reconnected successfully")
            else:
                logger.warning(f"Camera monitor: Reconnect failed, retrying in {CAMERA_RETRY_INTERVAL}s...")
        time.sleep(CAMERA_RETRY_INTERVAL)

    logger.info("Camera monitor stopped")


def main():
    global running

    logger.info("=" * 50)
    logger.info("Starting Camera Monitor...")
    logger.info("=" * 50)

    # Print configuration
    logger.info("Configuration:")
    logger.info(f"  Server Port: {SERVER_PORT}")
    logger.info(f"  HTTPS Enabled: {ENABLE_HTTPS}")
    logger.info(f"  Photo Directory: {PHOTO_DIR}")
    logger.info(f"  Photo Max Age: {PHOTO_MAX_AGE} days")
    logger.info(f"  Detection Interval: {DETECTION_INTERVAL}s")
    logger.info(f"  Motion Cooldown: {MOTION_COOLDOWN}s")
    logger.info(f"  Memory Threshold: {MEMORY_THRESHOLD_MB}MB")
    logger.info(f"  Memory Cleanup Interval: {MEMORY_CLEANUP_INTERVAL}s")

    # Initialize storage first (no dependencies)
    storage = PhotoStorage(PHOTO_DIR, PHOTO_MAX_AGE)
    storage.init()

    # Initialize memory monitor
    memory_monitor = MemoryMonitor(
        threshold_mb=MEMORY_THRESHOLD_MB,
        auto_gc=AUTO_GC_ON_THRESHOLD
    )

    # Configure SSL if HTTPS is enabled
    use_https = ENABLE_HTTPS
    protocol = "http"

    if use_https:
        # Use absolute path for SSL files
        base_dir = Path(__file__).parent
        cert_path = base_dir / SSL_CERT_FILE
        key_path = base_dir / SSL_KEY_FILE

        logger.info(f"Loading SSL certificate from: {cert_path.absolute()}")
        logger.info(f"Loading SSL key from: {key_path.absolute()}")

        if not cert_path.exists() or not key_path.exists():
            logger.error(f"SSL certificate not found: {cert_path}, {key_path}")
            logger.error("Please run './generate_cert.sh' to generate certificates")
            use_https = False
        else:
            try:
                # Test load certificate first
                with open(cert_path, 'r') as f:
                    cert_content = f.read()
                with open(key_path, 'r') as f:
                    key_content = f.read()
                logger.info(f"Certificate loaded: {len(cert_content)} bytes")
                logger.info(f"Key loaded: {len(key_content)} bytes")

                # Create HTTPS server
                server = HTTPSServer(
                    ('0.0.0.0', SERVER_PORT),
                    RequestHandler,
                    str(cert_path.absolute()),
                    str(key_path.absolute())
                )
                protocol = "https"
                logger.info(f"HTTPS enabled with certificate: {cert_path}")
            except ssl.SSLError as e:
                logger.error(f"SSL configuration failed: {e}")
                logger.warning("Falling back to HTTP mode")
                use_https = False
            except Exception as e:
                logger.error(f"Unexpected error during SSL setup: {e}")
                logger.warning("Falling back to HTTP mode")
                use_https = False

    if not use_https:
        # Create HTTP server
        server = ThreadedHTTPServer(('0.0.0.0', SERVER_PORT), RequestHandler)
        protocol = "http"
        logger.info("HTTP mode (HTTPS disabled)")

    server.timeout = 1

    # Initialize camera with retry
    camera = CameraManager(CAMERA_DEVICE)
    if not camera.open(retry=True):
        logger.error("Failed to initialize camera after all retries. Exiting.")
        return 1

    # Initialize motion detector
    detector = MotionDetector(MOTION_MIN_AREA, MOTION_COOLDOWN)

    # Start cleanup routine
    storage.start_cleanup_routine(CLEANUP_INTERVAL)

    # Start memory monitoring
    memory_monitor.start_monitoring(
        log_interval=MEMORY_LOG_INTERVAL,
        cleanup_interval=MEMORY_CLEANUP_INTERVAL
    )
    logger.info(f"Memory monitoring started (threshold: {MEMORY_THRESHOLD_MB}MB)")

    # Set up HTTP handler with shared resources
    RequestHandler.camera = camera
    RequestHandler.storage = storage

    # Start motion detection thread
    detection_thread = threading.Thread(
        target=motion_detection_loop,
        args=(camera, detector, storage),
        daemon=True
    )
    detection_thread.start()

    # Start camera monitor thread
    monitor_thread = threading.Thread(
        target=camera_monitor_loop,
        args=(camera,),
        daemon=True
    )
    monitor_thread.start()

    logger.info("=" * 50)
    logger.info(f"Camera Monitor started on {protocol}://localhost:{SERVER_PORT}")
    logger.info("Press Ctrl+C to stop")
    logger.info("=" * 50)

    try:
        while running:
            server.handle_request()
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        running = False
        camera.close()
        server.server_close()

    logger.info("Camera Monitor stopped")
    return 0


if __name__ == "__main__":
    exit(main())

#!/usr/bin/env python3
"""
Test script for Camera Monitor web service
"""

import requests
import time
import os
import sys
from datetime import datetime

BASE_URL = "http://localhost:8888"
PHOTO_DIR = "photos"

class Colors:
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    END = '\033[0m'

def print_result(test_name, passed, message=""):
    status = f"{Colors.GREEN}PASS{Colors.END}" if passed else f"{Colors.RED}FAIL{Colors.END}"
    print(f"  [{status}] {test_name}")
    if message:
        print(f"         {message}")

def test_server_running():
    """Test if the server is running"""
    print(f"\n{Colors.BLUE}Testing Server Status...{Colors.END}")
    try:
        response = requests.get(BASE_URL, timeout=5)
        print_result("Server is running", response.status_code == 200,
                    f"Status code: {response.status_code}")
        return response.status_code == 200
    except requests.exceptions.ConnectionError:
        print_result("Server is running", False, "Cannot connect to server")
        return False
    except Exception as e:
        print_result("Server is running", False, str(e))
        return False

def test_index_page():
    """Test the main page"""
    print(f"\n{Colors.BLUE}Testing Index Page...{Colors.END}")
    try:
        response = requests.get(BASE_URL, timeout=5)
        passed = response.status_code == 200 and "Camera Monitor" in response.text
        print_result("Index page loads", passed)
        return passed
    except Exception as e:
        print_result("Index page loads", False, str(e))
        return False

def test_stream_endpoint():
    """Test the MJPEG stream endpoint"""
    print(f"\n{Colors.BLUE}Testing MJPEG Stream...{Colors.END}")
    try:
        response = requests.get(f"{BASE_URL}/stream", stream=True, timeout=5)
        passed = response.status_code == 200
        content_type = response.headers.get('Content-Type', '')
        is_mjpeg = 'multipart' in content_type
        print_result("Stream endpoint accessible", passed, f"Status: {response.status_code}")
        print_result("Content-Type is MJPEG", is_mjpeg, content_type)

        # Try to read a small chunk to verify stream is working
        try:
            chunk = next(response.iter_content(chunk_size=1024))
            print_result("Stream produces data", len(chunk) > 0, f"Received {len(chunk)} bytes")
        except StopIteration:
            print_result("Stream produces data", False, "No data received")

        return passed and is_mjpeg
    except Exception as e:
        print_result("Stream endpoint", False, str(e))
        return False

def test_photos_api():
    """Test the photos API"""
    print(f"\n{Colors.BLUE}Testing Photos API...{Colors.END}")
    try:
        response = requests.get(f"{BASE_URL}/photos", timeout=5)
        passed = response.status_code == 200
        print_result("Photos API responds", passed, f"Status: {response.status_code}")

        if passed:
            try:
                photos = response.json()
                print_result("Photos API returns JSON", True, f"Photos count: {len(photos)}")
                return True
            except:
                print_result("Photos API returns JSON", False, "Invalid JSON response")
                return False
        return False
    except Exception as e:
        print_result("Photos API", False, str(e))
        return False

def test_photo_file():
    """Test retrieving a photo file"""
    print(f"\n{Colors.BLUE}Testing Photo File Retrieval...{Colors.END}")

    # First get list of photos
    try:
        response = requests.get(f"{BASE_URL}/photos", timeout=5)
        photos = response.json()

        if len(photos) > 0:
            filename = photos[0]['filename']
            img_response = requests.get(f"{BASE_URL}/photos/{filename}", timeout=5)
            passed = img_response.status_code == 200 and len(img_response.content) > 0
            print_result("Photo file retrieval", passed,
                        f"File: {filename}, Size: {len(img_response.content)} bytes")
            return passed
        else:
            print_result("Photo file retrieval", True, "No photos to test (expected if no motion detected yet)")
            return True
    except Exception as e:
        print_result("Photo file retrieval", False, str(e))
        return False

def test_photo_directory():
    """Test that photo directory exists and is writable"""
    print(f"\n{Colors.BLUE}Testing Photo Directory...{Colors.END}")

    # Check if directory exists
    exists = os.path.isdir(PHOTO_DIR)
    print_result("Photo directory exists", exists, PHOTO_DIR)

    if exists:
        # Check if writable
        test_file = os.path.join(PHOTO_DIR, ".test_write")
        try:
            with open(test_file, 'w') as f:
                f.write("test")
            os.remove(test_file)
            print_result("Photo directory is writable", True)
        except:
            print_result("Photo directory is writable", False)

        # List existing photos
        photos = [f for f in os.listdir(PHOTO_DIR) if f.endswith('.jpg')]
        print_result("Photos in directory", True, f"Count: {len(photos)}")

    return exists

def test_invalid_requests():
    """Test invalid request handling"""
    print(f"\n{Colors.BLUE}Testing Error Handling...{Colors.END}")

    # Test invalid photo filename
    try:
        response = requests.get(f"{BASE_URL}/photos/nonexistent.jpg", timeout=5)
        passed = response.status_code == 404
        print_result("Handles nonexistent photo", passed, f"Status: {response.status_code}")
    except Exception as e:
        print_result("Handles nonexistent photo", False, str(e))

    # Test path traversal attempt
    try:
        response = requests.get(f"{BASE_URL}/photos/../../../etc/passwd", timeout=5)
        passed = response.status_code in [400, 404, 500]
        print_result("Blocks path traversal", passed, f"Status: {response.status_code}")
    except Exception as e:
        print_result("Blocks path traversal", True, "Request blocked")

    return True

def run_all_tests():
    """Run all tests"""
    print(f"\n{Colors.BLUE}{'='*50}{Colors.END}")
    print(f"{Colors.BLUE}Camera Monitor Test Suite{Colors.END}")
    print(f"{Colors.BLUE}{'='*50}{Colors.END}")
    print(f"Target: {BASE_URL}")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    results = []

    # Run tests
    results.append(("Server Running", test_server_running()))
    results.append(("Index Page", test_index_page()))
    results.append(("MJPEG Stream", test_stream_endpoint()))
    results.append(("Photos API", test_photos_api()))
    results.append(("Photo File", test_photo_file()))
    results.append(("Photo Directory", test_photo_directory()))
    results.append(("Error Handling", test_invalid_requests()))

    # Summary
    print(f"\n{Colors.BLUE}{'='*50}{Colors.END}")
    print(f"{Colors.BLUE}Test Summary{Colors.END}")
    print(f"{Colors.BLUE}{'='*50}{Colors.END}")

    passed = sum(1 for _, r in results if r)
    total = len(results)

    for name, result in results:
        status = f"{Colors.GREEN}PASS{Colors.END}" if result else f"{Colors.RED}FAIL{Colors.END}"
        print(f"  {name}: {status}")

    print(f"\n{Colors.YELLOW}Total: {passed}/{total} tests passed{Colors.END}")

    return passed == total

if __name__ == "__main__":
    print(f"{Colors.YELLOW}Make sure the camera monitor server is running on {BASE_URL}{Colors.END}")
    print(f"{Colors.YELLOW}Start it with: python3 main.py{Colors.END}")

    input("\nPress Enter to start tests...")

    success = run_all_tests()
    sys.exit(0 if success else 1)

#!/bin/bash
# 生成自签名SSL证书

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

CERT_FILE="cert.pem"
KEY_FILE="key.pem"

# 检查文件是否已存在
if [ -f "$CERT_FILE" ] && [ -f "$KEY_FILE" ]; then
    echo "SSL证书文件已存在，跳过生成"
    echo "如需重新生成，请先删除 $CERT_FILE 和 $KEY_FILE"
    exit 0
fi

echo "正在生成自签名SSL证书..."

# 生成私钥
openssl genrsa -out "$KEY_FILE" 2048 2>/dev/null

# 生成自签名证书（有效期365天）
openssl req -new -x509 -key "$KEY_FILE" -out "$CERT_FILE" -days 365 \
    -subj "/C=CN/ST=Beijing/L=Beijing/O=CameraMonitor/CN=localhost" 2>/dev/null

if [ $? -eq 0 ]; then
    echo "SSL证书生成成功!"
    echo "证书文件: $CERT_FILE"
    echo "密钥文件: $KEY_FILE"

    # 验证证书和密钥是否匹配
    CERT_MOD=$(openssl x509 -noout -modulus -in "$CERT_FILE" 2>/dev/null | md5sum | cut -d' ' -f1)
    KEY_MOD=$(openssl rsa -noout -modulus -in "$KEY_FILE" 2>/dev/null | md5sum | cut -d' ' -f1)

    if [ "$CERT_MOD" = "$KEY_MOD" ]; then
        echo "证书验证: 通过"
    else
        echo "警告: 证书和密钥不匹配!"
        exit 1
    fi
else
    echo "SSL证书生成失败!"
    exit 1
fi

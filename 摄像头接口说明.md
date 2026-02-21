# 摄像头监控程序 - Web接口说明

## 基本信息

- **服务地址**: `https://localhost:8888`
- **协议**: HTTPS (默认启用)
- **SSL证书**: `cert.pem`
- **SSL密钥**: `key.pem`
- **方法**: GET / HEAD（所有接口均为只读）

---

## HTTPS 安全配置

### 证书说明

本服务默认启用HTTPS安全连接，使用自签名SSL证书：

| 配置项 | 文件 | 说明 |
|-------|------|------|
| SSL证书 | `cert.pem` | 自签名X.509证书 |
| SSL密钥 | `key.pem` | RSA私钥文件 |

### 生成证书

运行项目根目录下的脚本生成自签名证书：

```bash
./generate_cert.sh
```

或手动生成：

```bash
openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes
```

### 客户端访问注意事项

由于使用自签名证书，客户端访问时需要注意：

**1. 浏览器访问**
- 首次访问会提示"证书不受信任"
- 点击"高级" -> "继续访问"即可

**2. curl 命令行**
```bash
# 方式1: 使用 -k 参数跳过证书验证（推荐用于测试）
curl -k https://localhost:8888/photos

# 方式2: 指定CA证书
curl --cacert cert.pem https://localhost:8888/photos
```

**3. Python requests**
```python
import requests

# 方式1: 禁用SSL验证（仅测试用）
response = requests.get('https://localhost:8888/photos', verify=False)

# 方式2: 指定证书文件
response = requests.get('https://localhost:8888/photos', verify='cert.pem')
```

**4. JavaScript fetch**
```javascript
// 浏览器中需要先手动信任证书
fetch('https://localhost:8888/photos')
    .then(response => response.json())
    .then(data => console.log(data));
```

### 环境变量配置

在 `.env` 文件中配置HTTPS：

```bash
# 是否启用HTTPS (true/false)
ENABLE_HTTPS=true

# SSL证书文件路径
SSL_CERT_FILE=cert.pem

# SSL密钥文件路径
SSL_KEY_FILE=key.pem

# HTTP服务端口
SERVER_PORT=8888
```

### HTTPS回退机制

如果SSL证书文件不存在或配置失败，服务会自动回退到HTTP模式，并在日志中显示警告：

```
SSL certificate not found: cert.pem, key.pem
Please run './generate_cert.sh' to generate certificates
HTTP mode (HTTPS disabled)
```

---

## 接口列表

| 接口 | 方法 | 说明 |
|-----|------|------|
| `/` | GET | 主页面 |
| `/stream` | GET | MJPEG实时视频流 |
| `/photos` | GET, HEAD | 全部照片列表 |
| `/photos/dates` | GET, HEAD | 日期列表（含每日照片数） |
| `/photos/date/{date}` | GET, HEAD | 指定日期的照片列表 |
| `/photos/{filename}` | GET, HEAD | 获取单张照片 |
| `/static/{filepath}` | GET | 静态资源文件 |

---

## 1. 主页面

### 请求

```
GET https://localhost:8888/
GET https://localhost:8888/index.html
```

### 响应

| 字段 | 值 |
|-----|-----|
| Content-Type | text/html |
| 状态码 | 200 |

### 示例

```bash
curl -k https://localhost:8888/
```

---

## 2. MJPEG实时视频流

### 请求

```
GET https://localhost:8888/stream
```

### 响应头

| 字段 | 值 |
|-----|-----|
| Content-Type | multipart/x-mixed-replace; boundary=frame |
| Cache-Control | no-cache |
| Connection | keep-alive |
| 状态码 | 200 |

### 响应格式

MJPEG流格式，每个帧的格式如下：

```
--frame
Content-Type: image/jpeg

[binary jpeg data]
```

### 说明

- 返回MJPEG格式的实时视频流
- 每帧为JPEG格式图片，质量80%
- 分辨率：640x480
- 帧率：约30fps
- 支持长连接，持续推送视频帧
- 摄像头断开时自动等待重连

### 使用示例

**HTML嵌入**:
```html
<img src="https://localhost:8888/stream" />
```

**命令行测试**:
```bash
curl -k https://localhost:8888/stream
```

---

## 3. 全部照片列表

### 请求

```
GET https://localhost:8888/photos
HEAD https://localhost:8888/photos  # 仅检查接口可用性
```

### 响应

| 字段 | 值 |
|-----|-----|
| Content-Type | application/json |
| 状态码 | 200 |

### 响应格式

JSON数组，按时间倒序排列（最新在前）

```json
[
  {
    "filename": "motion_20260213_201530.jpg",
    "timestamp": "2026-02-13T20:15:30",
    "size": 84317
  },
  {
    "filename": "motion_20260213_201000.jpg",
    "timestamp": "2026-02-13T20:10:00",
    "size": 82500
  }
]
```

### 字段说明

| 字段 | 类型 | 说明 |
|-----|------|------|
| filename | string | 文件名，格式：`motion_YYYYMMDD_HHMMSS.jpg` |
| timestamp | string | ISO 8601格式时间戳（基于文件修改时间） |
| size | number | 文件大小（字节） |

### 示例

```bash
curl -k https://localhost:8888/photos
```

---

## 4. 日期列表

获取所有有照片的日期及其照片数量，用于按日期筛选照片。

### 请求

```
GET https://localhost:8888/photos/dates
HEAD https://localhost:8888/photos/dates  # 仅检查接口可用性
```

### 响应

| 字段 | 值 |
|-----|-----|
| Content-Type | application/json |
| 状态码 | 200 |

### 响应格式

JSON数组，按日期倒序排列（最新日期在前）

```json
[
  {
    "date": "20260221",
    "displayDate": "2026-02-21",
    "count": 15
  },
  {
    "date": "20260220",
    "displayDate": "2026-02-20",
    "count": 8
  },
  {
    "date": "20260219",
    "displayDate": "2026-02-19",
    "count": 23
  }
]
```

### 字段说明

| 字段 | 类型 | 说明 |
|-----|------|------|
| date | string | 日期标识，格式：`YYYYMMDD`（如 `20260221`），用于请求该日期的照片 |
| displayDate | string | 显示格式日期，格式：`YYYY-MM-DD`（如 `2026-02-21`），便于前端展示 |
| count | number | 该日期的照片数量 |

### 实现逻辑

- 从照片文件名中提取日期部分（如 `motion_20260221_143052.jpg` → `20260221`）
- 按日期分组统计照片数量
- 结果按日期降序排列

### 使用场景

1. 构建日期选择器，让用户选择查看特定日期的照片
2. 显示日历视图，标注每天的照片数量
3. 快速统计各日期的照片分布

### 示例

```bash
# 获取日期列表
curl -k https://localhost:8888/photos/dates

# 检查接口可用性
curl -k -I https://localhost:8888/photos/dates
```

---

## 5. 按日期获取照片列表

获取指定日期的所有照片，返回格式与 `/photos` 接口相同。

### 请求

```
GET https://localhost:8888/photos/date/{date}
HEAD https://localhost:8888/photos/date/{date}
```

### 路径参数

| 参数 | 类型 | 必填 | 说明 |
|-----|------|------|------|
| date | string | 是 | 日期，格式：`YYYYMMDD`（8位数字，如 `20260221`） |

### 响应

**成功**:

| 字段 | 值 |
|-----|-----|
| Content-Type | application/json |
| 状态码 | 200 |

**失败**:

| 状态码 | 说明 |
|-------|------|
| 400 | 日期格式无效（非8位数字） |

### 响应格式

JSON数组，格式与 `/photos` 接口相同，按时间倒序排列

```json
[
  {
    "filename": "motion_20260221_235959.jpg",
    "timestamp": "2026-02-21T23:59:59",
    "size": 85000
  },
  {
    "filename": "motion_20260221_120000.jpg",
    "timestamp": "2026-02-21T12:00:00",
    "size": 72000
  }
]
```

### 字段说明

| 字段 | 类型 | 说明 |
|-----|------|------|
| filename | string | 文件名，格式：`motion_YYYYMMDD_HHMMSS.jpg` |
| timestamp | string | ISO 8601格式时间戳 |
| size | number | 文件大小（字节） |

### 日期格式验证

- 日期必须为8位纯数字
- 格式：`YYYYMMDD`
- 示例：`20260221` 表示 2026年2月21日

### 使用示例

```bash
# 获取2026年2月21日的照片
curl -k https://localhost:8888/photos/date/20260221

# 获取2026年2月13日的照片
curl -k https://localhost:8888/photos/date/20260213

# 无效日期格式（返回400错误）
curl -k https://localhost:8888/photos/date/2026-02-21
curl -k https://localhost:8888/photos/date/2026221
```

### 实现逻辑

- 验证日期格式为8位数字
- 筛选文件名以 `motion_{date}_` 开头的照片
- 返回匹配的照片列表

---

## 6. 获取单张照片

### 请求

```
GET https://localhost:8888/photos/{filename}
HEAD https://localhost:8888/photos/{filename}  # 图片库预检查
```

### 路径参数

| 参数 | 类型 | 必填 | 说明 |
|-----|------|------|------|
| filename | string | 是 | 照片文件名 |

### 响应

**成功**:

| 字段 | 值 |
|-----|-----|
| Content-Type | image/jpeg |
| 状态码 | 200 |
| Body | JPEG二进制数据 |

**失败**:

| 状态码 | 说明 |
|-------|------|
| 404 | 照片不存在或文件名无效 |

### 安全限制

- 禁止路径遍历攻击（`..`、`/`字符会被拒绝）
- 只能访问`photos/`目录下的文件

### HEAD 请求说明

HEAD 请求用于预检查图片是否存在，Coil 等图片库会使用此方法：
- 返回 200 表示图片存在
- 返回 404 表示图片不存在
- 不返回图片内容，仅返回响应头

### 示例

```bash
# 获取照片
curl -k -o photo.jpg https://localhost:8888/photos/motion_20260213_201530.jpg

# 检查照片是否存在（HEAD请求）
curl -k -I https://localhost:8888/photos/motion_20260213_201530.jpg

# 无效文件名（返回404）
curl -k https://localhost:8888/photos/../etc/passwd
```

---

## 7. 静态资源文件

### 请求

```
GET https://localhost:8888/static/{filepath}
```

### 路径参数

| 参数 | 类型 | 必填 | 说明 |
|-----|------|------|------|
| filepath | string | 是 | 相对于`web/static/`目录的文件路径 |

### 响应

| 字段 | 值 |
|-----|-----|
| Content-Type | 根据文件扩展名自动判断 |
| 状态码 | 200（成功）或 404（文件不存在） |

### 支持的Content-Type

| 扩展名 | Content-Type |
|-------|-------------|
| .html | text/html |
| .css | text/css |
| .js | application/javascript |
| .json | application/json |
| .png | image/png |
| .jpg, .jpeg | image/jpeg |
| .gif | image/gif |
| .svg | image/svg+xml |
| 其他 | application/octet-stream |

### 示例

```bash
curl -k https://localhost:8888/static/index.html
```

---

## HEAD 请求支持

以下接口支持 HEAD 方法，用于预检查资源是否存在：

| 接口 | HEAD 支持说明 |
|-----|--------------|
| `/` | 检查主页是否可访问 |
| `/photos` | 检查接口是否可用 |
| `/photos/dates` | 检查接口是否可用 |
| `/photos/date/{date}` | 检查指定日期是否有照片 |
| `/photos/{filename}` | 检查照片文件是否存在（Coil 图片库使用） |

### 示例

```bash
# 检查照片是否存在
curl -k -I https://localhost:8888/photos/motion_20260221_120000.jpg
# 返回 HTTP/1.1 200 OK 表示存在
# 返回 HTTP/1.1 404 Not Found 表示不存在

# 检查2026年2月21日是否有照片
curl -k -I https://localhost:8888/photos/date/20260221
```

---

## 错误响应

### 400 Bad Request

当请求参数格式无效时返回：

```
HTTP/1.1 400 Bad Request
Content-Type: text/html

<head>
<title>Error response</title>
</head>
<body>
<h1>400 Bad Request</h1>
<p>Invalid date format. Use YYYYMMDD</p>
</body>
```

### 404 Not Found

当请求的资源不存在时返回：

```
HTTP/1.1 404 Not Found
Content-Type: text/html

<head>
<title>Error response</title>
</head>
<body>
<h1>404 Not Found</h1>
<p>File not found</p>
</body>
```

---

## 完整客户端示例

### 1. curl 命令行工具

```bash
# 获取日期列表
curl -k https://localhost:8888/photos/dates

# 获取今天的照片（假设今天是2026-02-21）
curl -k https://localhost:8888/photos/date/20260221

# 获取全部照片列表
curl -k https://localhost:8888/photos

# 下载最新照片
curl -k -s https://localhost:8888/photos | jq -r '.[0].filename' | xargs -I {} curl -k -O https://localhost:8888/photos/{}

# 保存视频流（前100帧）
curl -k https://localhost:8888/stream --output stream.mjpeg --max-filesize 10M
```

### 2. Python 客户端

```python
import requests
import urllib3

# 禁用SSL警告（仅用于自签名证书测试）
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_URL = 'https://localhost:8888'

# 获取日期列表
dates_response = requests.get(f'{BASE_URL}/photos/dates', verify=False)
dates = dates_response.json()
print(f"共有 {len(dates)} 天的照片")
for d in dates:
    print(f"  {d['displayDate']}: {d['count']} 张")

# 获取指定日期的照片
if dates:
    date = dates[0]['date']
    photos_response = requests.get(f'{BASE_URL}/photos/date/{date}', verify=False)
    photos = photos_response.json()
    print(f"\n{date} 的照片:")
    for photo in photos[:5]:
        print(f"  {photo['filename']} - {photo['size']/1024:.1f}KB")

# 下载最新照片
if dates:
    date = dates[0]['date']
    photos = requests.get(f'{BASE_URL}/photos/date/{date}', verify=False).json()
    if photos:
        filename = photos[0]['filename']
        img_data = requests.get(f'{BASE_URL}/photos/{filename}', verify=False).content
        with open(filename, 'wb') as f:
            f.write(img_data)
        print(f"\n已下载: {filename}")
```

### 3. JavaScript/HTML 页面

```html
<!DOCTYPE html>
<html>
<head>
    <title>摄像头监控</title>
    <style>
        .container { max-width: 800px; margin: 0 auto; font-family: sans-serif; }
        #stream { width: 100%; border: 1px solid #ccc; }
        .date-selector { margin: 20px 0; }
        .date-selector select { padding: 8px 15px; font-size: 16px; }
        #photos { display: flex; flex-wrap: wrap; gap: 10px; }
        #photos img { width: 200px; height: 150px; object-fit: cover; cursor: pointer; }
    </style>
</head>
<body>
    <div class="container">
        <h1>实时监控</h1>
        <img id="stream" src="https://localhost:8888/stream" />

        <h2>历史照片</h2>
        <div class="date-selector">
            <label>选择日期: </label>
            <select id="date-select" onchange="loadPhotos()">
                <option value="">加载中...</option>
            </select>
        </div>
        <div id="photos"></div>
    </div>

    <script>
        const BASE_URL = 'https://localhost:8888';

        // 加载日期列表
        async function loadDates() {
            const response = await fetch(`${BASE_URL}/photos/dates`);
            const dates = await response.json();

            const select = document.getElementById('date-select');
            select.innerHTML = '<option value="">-- 选择日期 --</option>';

            dates.forEach(item => {
                const option = document.createElement('option');
                option.value = item.date;
                option.textContent = `${item.displayDate} (${item.count}张)`;
                select.appendChild(option);
            });

            // 自动选择今天
            const today = new Date();
            const todayStr = `${today.getFullYear()}${String(today.getMonth()+1).padStart(2,'0')}${String(today.getDate()).padStart(2,'0')}`;
            if (dates.some(d => d.date === todayStr)) {
                select.value = todayStr;
                loadPhotos();
            }
        }

        // 加载指定日期的照片
        async function loadPhotos() {
            const date = document.getElementById('date-select').value;
            const container = document.getElementById('photos');
            container.innerHTML = '';

            if (!date) return;

            const response = await fetch(`${BASE_URL}/photos/date/${date}`);
            const photos = await response.json();

            photos.forEach(photo => {
                const img = document.createElement('img');
                img.src = `${BASE_URL}/photos/${photo.filename}`;
                img.title = `${photo.timestamp} - ${(photo.size/1024).toFixed(1)}KB`;
                container.appendChild(img);
            });
        }

        loadDates();
    </script>
</body>
</html>
```

---

## 系统配置

| 配置项 | 环境变量 | 默认值 | 说明 |
|-------|---------|-------|------|
| 服务端口 | SERVER_PORT | 8888 | HTTPS/HTTP服务监听端口 |
| HTTPS启用 | ENABLE_HTTPS | true | 是否启用HTTPS |
| SSL证书 | SSL_CERT_FILE | cert.pem | SSL证书文件路径 |
| SSL密钥 | SSL_KEY_FILE | key.pem | SSL私钥文件路径 |
| 摄像头设备 | CAMERA_DEVICE | 0 | 摄像头设备编号 |
| 照片保留天数 | PHOTO_MAX_AGE | 5 | 超过5天的照片自动清理 |
| 清理检查间隔 | CLEANUP_INTERVAL | 3600 | 每小时检查一次过期照片（秒） |
| 视频分辨率 | - | 640x480 | 摄像头采集分辨率 |
| JPEG质量 | - | 80% | 视频流和照片的压缩质量 |
| 运动检测最小面积 | MOTION_MIN_AREA | 3000 | 触发拍照的最小运动区域面积（像素） |
| 运动检测冷却时间 | MOTION_COOLDOWN | 2 | 两次检测之间的最小间隔（秒） |
| 检测间隔 | DETECTION_INTERVAL | 0.3 | 运动检测的帧间隔（秒） |
| 拍照延迟 | CAPTURE_DELAY | 0.5 | 检测到运动后的拍照延迟（秒） |

---

## 安全建议

1. **生产环境**: 建议使用正规CA机构签发的SSL证书，而非自签名证书
2. **网络访问**: 建议配合防火墙限制访问IP范围
3. **证书保护**: `key.pem`私钥文件应设置严格的文件权限（如 `chmod 600 key.pem`）
4. **定期更新**: 自签名证书有效期通常为1年，需定期更新

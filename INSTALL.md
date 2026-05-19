# 本地部署指南（针对 RTX 5080 / Blackwell）

本指南把整套数字人流水线从零部署到一台 RTX 5080 机器上。预计耗时
**45 分钟到 1.5 小时**（主要是下载模型权重的网络时间），磁盘占用约
**25 GB**。

## 0. 总览

要装的东西分两层：

```
┌─────────────────────────────────────────┐
│  DHP（本仓库，编排层）                  │
│  ├─ FastAPI Web UI                      │
│  ├─ 任务队列                            │
│  └─ FFmpeg 合成                         │
└─────────────────────────────────────────┘
              │ 调用
              ▼
┌─────────────────────────────────────────┐
│  四个外部模型（各自独立 repo）          │
│  ├─ CosyVoice2     （配音）            │
│  ├─ WhisperX       （字幕对齐）         │
│  ├─ MuseTalk       （嘴型驱动）         │
│  └─ FFmpeg         （视频合成）         │
└─────────────────────────────────────────┘
              │ 用到
              ▼
┌─────────────────────────────────────────┐
│  系统层                                 │
│  ├─ NVIDIA 驱动 ≥ 570                  │
│  ├─ CUDA Toolkit 12.8                  │
│  ├─ Python 3.11                        │
│  └─ Ubuntu 22.04（WSL2 或裸机）        │
└─────────────────────────────────────────┘
```

## 1. 操作系统

**强烈推荐 WSL2 + Ubuntu 22.04**，理由：
- 5080 在 WSL2 下完全可用，性能损失 < 3%
- 90% 的 ML 项目脚本都假设 Linux，Windows 原生踩坑成本极高
- 不影响平时 Windows 工作

### Windows 端启用 WSL2

PowerShell 管理员模式：

```powershell
wsl --install -d Ubuntu-22.04
wsl --set-default-version 2
```

重启后进入 Ubuntu 设密码即可。

### 装 NVIDIA Windows 驱动

只在 **Windows 主机**装驱动（≥ 572.xx 版本），**不要**在 WSL 里再装一遍——驱动透传过去会自动可用。装完在 WSL 里验证：

```bash
nvidia-smi      # 应该看到 RTX 5080，CUDA Version: 12.8+
```

## 2. CUDA Toolkit 12.8

```bash
# WSL/Ubuntu 22.04
wget https://developer.download.nvidia.com/compute/cuda/repos/wsl-ubuntu/x86_64/cuda-keyring_1.1-1_all.deb
sudo dpkg -i cuda-keyring_1.1-1_all.deb
sudo apt update
sudo apt install -y cuda-toolkit-12-8

# 加入 PATH（写进 ~/.bashrc）
echo 'export PATH=/usr/local/cuda-12.8/bin:$PATH' >> ~/.bashrc
echo 'export LD_LIBRARY_PATH=/usr/local/cuda-12.8/lib64:$LD_LIBRARY_PATH' >> ~/.bashrc
source ~/.bashrc

nvcc --version  # 应显示 release 12.8
```

## 3. Python 3.11 + 基础工具

```bash
sudo apt install -y python3.11 python3.11-venv python3-pip ffmpeg git \
                    fonts-noto-cjk fonts-noto-cjk-extra
```

> Noto CJK 字体是给字幕烧入用的。装错字体会出现方框字幕。

## 4. 建虚拟环境

把 DHP 和四个模型放进同一个 venv 里最省事：

```bash
mkdir -p ~/dhp-stack && cd ~/dhp-stack
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip wheel
```

## 5. 装 PyTorch（**5080 关键步骤**）

5080 是 Blackwell（sm_120），必须用 CUDA 12.8 的 PyTorch。普通版会报
`no kernel image is available`。

```bash
pip install --index-url https://download.pytorch.org/whl/cu128 \
            torch torchvision torchaudio
```

验证：

```bash
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
# 期望输出：2.6.0+cu128 True NVIDIA GeForce RTX 5080
```

## 6. 装 DHP 本身

```bash
cd ~/dhp-stack
git clone <你的仓库 URL> dhp
cd dhp
pip install -r requirements.txt
pip install -e .         # 让 `dhp` 命令可用
```

跑一次自带的测试：

```bash
pytest -q       # 期望 41 passed
```

## 7. 装四个外部模型

### 7.1 CosyVoice2（配音）

```bash
cd ~/dhp-stack
git clone --recursive https://github.com/FunAudioLLM/CosyVoice
cd CosyVoice
pip install -r requirements.txt

# 下载权重（约 1.5 GB）
pip install -U "huggingface_hub[cli]"
huggingface-cli download FunAudioLLM/CosyVoice2-0.5B \
                          --local-dir pretrained_models/CosyVoice2-0.5B
```

### 7.2 WhisperX（字幕对齐）

```bash
cd ~/dhp-stack
pip install whisperx     # large-v3 权重首次运行时自动下载，约 3 GB

# 中文对齐模型需要 wav2vec2 中文版（首次运行也会自动拉）
```

### 7.3 MuseTalk（嘴型驱动）

```bash
cd ~/dhp-stack
git clone https://github.com/TMElyralab/MuseTalk
cd MuseTalk
pip install -r requirements.txt

# 权重（约 2 GB，包含 MuseTalk + whisper-tiny + dwpose + sd-vae）
mkdir -p models
huggingface-cli download TMElyralab/MuseTalk --local-dir models/musetalk
huggingface-cli download stabilityai/sd-vae-ft-mse --local-dir models/sd-vae-ft-mse
huggingface-cli download yzd-v/DWPose --local-dir models/dwpose

# 验证：跑一次官方 demo
python -m scripts.inference --inference_config configs/inference/test.yaml
```

### 7.4 FFmpeg

第 3 步已经装了，跳过。验证：

```bash
ffmpeg -version | head -1     # 应显示 ffmpeg version 4.x 或更高
```

## 8. 配置 DHP

```bash
cd ~/dhp-stack/dhp
cp dhp.example.toml dhp.toml
```

编辑 `dhp.toml`，把这几个路径改成你机器上的真实位置：

```toml
[paths]
library = "/home/你/dhp-stack/assets"
output  = "/home/你/dhp-stack/out"

[backends.cosyvoice2]
repo = "/home/你/dhp-stack/CosyVoice"

[backends.whisperx]
model = "large-v3"
device = "cuda"
language = "zh"

[backends.musetalk]
repo = "/home/你/dhp-stack/MuseTalk"
```

## 9. 启动

```bash
# 设个长一点的随机访问令牌
export DHP_API_TOKEN=$(openssl rand -hex 24)
echo "你的令牌：$DHP_API_TOKEN"   # 记下来粘到浏览器里

python -m dhp serve --port 8765
```

Windows 浏览器打开 `http://localhost:8765`，顶栏粘令牌，开始用。

## 10. 准备第一批素材

| 类型 | 格式 | 建议 |
|---|---|---|
| 数字人形象 | 静态正脸 png/jpg，或 5-10s 视频 | 1080×1920，光照均匀，正脸 |
| 声音样本 | 10-30s wav，44.1 kHz | 单人清晰朗读，无背景噪音 |
| 背景 | 9:16 png/jpg/mp4 | 与数字人风格统一 |
| BGM | m4a/mp3 | 选 30 秒以上能循环的 |

录完按「素材库」标签拖进去，**数字人如果是绿幕拍的记得勾上「绿幕抠像」**。

## 11. 验证端到端

1. 渲染面板选好「数字人」「背景」
2. 粘一段 50 字左右的脚本
3. 点「开始渲染」
4. 切到「任务队列」看进度
5. 完成后点下载

第一次跑会慢一些（要加载模型），后续 30 秒视频约 30-50 秒出片。

## 常见报错

### `no kernel image is available for execution on the device`
→ PyTorch 版本太老。**第 5 步**必须用 cu128 的 wheel。

### `RuntimeError: CUDA error: out of memory`
→ 同时开了多个推理任务。`dhp.toml` 里 `[batch] workers = 1`。

### `FileNotFoundError: ...checkpoints/musetalk.pth`
→ MuseTalk 权重没下完整。重新跑 `huggingface-cli download` 那几行。

### 字幕显示成方框
→ 字体没装。`sudo apt install fonts-noto-cjk fonts-noto-cjk-extra`。

### `ImportError: libcudnn.so.9: cannot open shared object file`
→ cuDNN 版本不匹配。`pip install nvidia-cudnn-cu12==9.*`

### WSL2 里 `nvidia-smi` 提示找不到
→ Windows 主机驱动版本太低，升到 ≥ 572.xx。

## 一键检查脚本

```bash
python - <<'EOF'
import importlib, shutil, subprocess
checks = [
    ("PyTorch CUDA",  lambda: __import__("torch").cuda.is_available()),
    ("CosyVoice repo", lambda: __import__("os").path.exists("../CosyVoice/cosyvoice")),
    ("MuseTalk repo",  lambda: __import__("os").path.exists("../MuseTalk/scripts")),
    ("whisperx",       lambda: importlib.import_module("whisperx") is not None),
    ("ffmpeg",         lambda: shutil.which("ffmpeg") is not None),
    ("CJK font",       lambda: subprocess.run(["fc-list", ":lang=zh"], capture_output=True).stdout != b""),
]
for name, fn in checks:
    try:
        ok = bool(fn())
    except Exception as e:
        ok = False
    print(f"{'✅' if ok else '❌'} {name}")
EOF
```

跑这段如果全是 ✅，就可以开工了。

# 打包发行流程

把 DHP 编译成单文件桌面 App，带 license + 硬件绑定。

## 一次性设置（签发方做一次）

```bash
# 1. 生成 RSA 密钥对，私钥保管好，公钥会编进 App
python build/keygen.py --passphrase 你的私钥密码
# → build/keys/dhp_private.pem  ← 不要进 git（.gitignore 已忽略）
# → build/keys/dhp_public.pem   ← 编进 binary 的公钥
```

私钥泄露 = license 体系作废。建议加密保存在密码管理器里。

## 构建桌面 App

```bash
pip install nuitka ordered-set zstandard pywebview

# 启用 license 校验的发行版
python build/build.py --pubkey build/keys/dhp_public.pem

# 不带 license 的开发版（任何机器可运行）
python build/build.py
```

产物：
- Linux:   `dist/dhp-app`
- Windows: `dist/dhp-app.exe`
- macOS:   `dist/dhp-app.app`

第一次编译约 5-15 分钟，之后 Nuitka 有缓存会快很多。

## 签发 license 给客户

客户先运行 `dhp fingerprint` 拿到他的机器指纹（12 位十六进制）：

```
$ dhp-app fingerprint
7bc0fdcfc661
```

签发方用私钥签一份 license：

```bash
python build/sign_license.py \
    --customer "张医生" \
    --machine-fp 7bc0fdcfc661 \
    --days 365 \
    --features render,batch,encrypt \
    --out customer_zhang.dhpl
```

把 `customer_zhang.dhpl` 发给客户，让他放到：
- Windows: `%APPDATA%\dhp\license.dhpl`
- macOS:   `~/Library/Application Support/dhp/license.dhpl`
- Linux:   `~/.config/dhp/license.dhpl`

启动 App 会自动检查这个文件。

## License 文件格式（v2）

签发出的 `.dhpl` 是**二进制加密容器**，外人 cat / 文本编辑器打开都是
不可读字节。结构：

```
magic "DHPL" | version=0x02 | salt(16) | nonce(12) | AES-GCM(JSON+签名)
```

内层是 RSA-PSS 签名后的 JSON。外层 AES 密钥由公钥指纹 HKDF 派生，
App 持有公钥就能解开（公钥已编进 binary）。这是**混淆层**——加上后：

- 用户用文本编辑器看不到客户名、有效期等字段
- 修改任一字节会被 GCM tag 拒绝
- 真正的防伪造仍由内层 RSA 签名保证

需要纯明文 v1（调试用）：加 `--plaintext` 参数。

## 安全等级

这套方案的实际防护力：
- ✅ **RSA-2048 PSS 签名**：私钥不泄露的前提下，license 无法伪造
- ✅ **AES-256-GCM 容器**：license 文件外观完全不可读
- ✅ **硬件绑定**：license 拷贝到别的机器无法启动
- ✅ **Nuitka 编译**：Python 源码 → C++ → 机器码，不是 PyInstaller 那种解压
- ✅ **过期自动失效**：到期后即便机器对、签名对也拒绝
- ⚠️  **不防内存 dump / 调试器**：专业逆向 + IDA Pro 仍能拿到运行时的解密结果
- ⚠️  **不防"我把整个 dhpl + binary 一起拷走"**：硬件指纹必须每台机器单签

对于一般的内部分发 / 小范围销售场景，门槛已经足够。要求更高的（防 0day 逆向）需要硬件加密狗或线上验证服务，不在本工具范围内。

## 客户那边的部署

客户拿到的只有两个文件：
1. `dhp-app.exe` （编译好的 App）
2. `license.dhpl`（针对他机器签发的授权）

加上 `INSTALL.md` 里说的 PyTorch + CosyVoice2 + MuseTalk + WhisperX 安装（这些必须独立装，不可能塞进 App）。然后双击 `dhp-app.exe` 就能用。

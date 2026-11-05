# 生成可交付的便携包：dist\OzonWorkbench\
# 用法：PowerShell 执行 .\build_portable.ps1
# 注意：本文件必须以 UTF-8 BOM 保存，否则 PowerShell 5.1 会按 GBK 解析中文路径。

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$name = 'OzonWorkbench'
$target = Join-Path $root "dist\$name"
$gbk = [System.Text.Encoding]::GetEncoding(936)

if (Test-Path -LiteralPath $target) {
    Remove-Item -LiteralPath $target -Recurse -Force
}
New-Item -ItemType Directory -Path $target -Force | Out-Null

foreach ($item in @('app', 'scripts', 'references', 'tests')) {
    $source = Join-Path $root $item
    if (Test-Path -LiteralPath $source) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $target $item) -Recurse -Force
    }
}
foreach ($file in @('run_app.bat', 'setup_env.ps1', 'README.md', 'SKILL.md')) {
    $source = Join-Path $root $file
    if (Test-Path -LiteralPath $source) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $target $file) -Force
    }
}

# 清掉缓存与示例产物
Get-ChildItem -LiteralPath $target -Recurse -Force -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }

$launcher = @"
@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
echo 正在启动 Ozon 精铺工作台，浏览器将自动打开 http://127.0.0.1:8765
echo 若浏览器未自动打开，请手动访问该地址。关闭本窗口即停止服务。
call run_app.bat
endlocal
"@
[System.IO.File]::WriteAllText((Join-Path $target 'start.bat'), $launcher, $gbk)

$guide = @"
Ozon 精铺工作台 - 快速开始
================================

1. 双击 start.bat 启动（首次会提示配置密钥，也可之后运行 setup_env.ps1 配置）。
2. 浏览器访问 http://127.0.0.1:8765
3. 需要配置的凭据（保存在 Windows 用户环境变量，不写入任何文件）：
   - OPENAI_API_KEY / OPENAI_API_BASE / OPENAI_PROXY   文案与图片生成通道
   - 免费模型：SILICONFLOW_API_KEY、ZHIPU_API_KEY、DASHSCOPE_API_KEY、GROQ_API_KEY
   - OZON_CLIENT_ID / OZON_API_KEY                     Ozon 卖家后台上传通道
   运行 setup_env.ps1 可交互式写入，或修改 run_app.bat 同级的环境变量。
4. 四个工作模式：市场扫描 / 效果诊断 / 一键生成商品包 / 发布到 Ozon。
   其中"发布到 Ozon"默认只返回精确预览，必须二次确认才会真正提交。

常见问题
--------------------------------
- 提示找不到 Python：安装 Python 3.10+ 并勾选 Add to PATH，或把 python.exe 路径写进 run_app.bat。
- 生成按钮无响应：检查 /api/config 页面里的通道状态，未配置密钥的通道会自动跳过。
- 上传被拒绝：先点"发布预览"，确认没有阻断项（缺少 offer_id / price / vat 等）后再确认提交。
"@
[System.IO.File]::WriteAllText((Join-Path $target '使用说明.txt'), $guide, $gbk)

$zip = Join-Path $root "dist\$name.zip"
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Compress-Archive -LiteralPath $target -DestinationPath $zip -CompressionLevel Optimal

$files = Get-ChildItem -LiteralPath $target -Recurse -File -Force
$size = [Math]::Round(($files | Measure-Object -Property Length -Sum).Sum / 1KB, 1)
$zipSize = [Math]::Round((Get-Item -LiteralPath $zip).Length / 1KB, 1)
Write-Host "便携目录：$target ($size KB, $($files.Count) 个文件)"
Write-Host "压缩包：$zip ($zipSize KB)"

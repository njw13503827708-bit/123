# 交互式配置本机凭证。密钥只在终端输入，写入 Windows 用户环境变量，
# 不会保存到项目文件、不会写入日志、不会回显。
# 用法：PowerShell 执行 .\setup_env.ps1

$ErrorActionPreference = 'Stop'

function Set-Value($name, $prompt, $secret) {
    $current = [Environment]::GetEnvironmentVariable($name, 'User')
    $state = if ($current) { "当前已设置（$($current.Length) 字符）" } else { "未设置" }
    Write-Host ""
    Write-Host "$prompt  [$state]" -ForegroundColor Cyan
    $input_value = if ($secret) { Read-Host "输入值（直接回车跳过）" -AsSecureString } else { Read-Host "输入值（直接回车跳过）" }
    if (-not $input_value -or ($input_value -is [System.Security.SecureString] -and $input_value.Length -eq 0)) {
        Write-Host "  已跳过" -ForegroundColor DarkGray
        return
    }
    if ($input_value -is [System.Security.SecureString]) {
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
            [Runtime.InteropServices.Marshal]::SecureStringToBSTR($input_value))
    } else {
        $plain = $input_value
    }
    [Environment]::SetEnvironmentVariable($name, $plain, 'User')
    Write-Host "  已写入 $name" -ForegroundColor Green
}

Write-Host "=== Ozon 工作台凭证配置 ===" -ForegroundColor Yellow
Write-Host "重新打开终端或重启应用后生效。"

Set-Value 'OPENAI_BASE_URL' 'OpenAI 兼容网关地址（例如自建网关，留空则用官方）' $false
Set-Value 'OPENAI_API_KEY'  'OpenAI 密钥' $true
Set-Value 'OPENAI_PROXY'    'HTTP 代理（例如 http://127.0.0.1:7890）' $false
Set-Value 'SILICONFLOW_API_KEY' '硅基流动密钥（免费额度）' $true
Set-Value 'ZHIPU_API_KEY'        '智谱 GLM 密钥（免费额度）' $true
Set-Value 'DASHSCOPE_API_KEY'    '阿里云百炼密钥' $true
Set-Value 'GROQ_API_KEY'         'Groq 密钥（免费额度）' $true
Set-Value 'OZON_CLIENT_ID'  'Ozon Seller API Client-Id' $false
Set-Value 'OZON_API_KEY'    'Ozon Seller API Api-Key' $true

Write-Host ""
Write-Host "完成。运行 .\run_app.bat 启动，点右上角齿轮查看通道状态。" -ForegroundColor Green

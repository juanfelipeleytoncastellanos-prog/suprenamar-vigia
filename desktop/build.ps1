# Compila la aplicación de escritorio Vigía IA -> descargas\VigiaIA.exe
# Uso (desde PowerShell):  powershell -ExecutionPolicy Bypass -File desktop\build.ps1
$ErrorActionPreference = "Stop"
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$raiz = Split-Path -Parent $aqui
$cache = Join-Path $aqui ".cache"
$versionSdk = "1.0.4370.26"
$sdk = Join-Path $cache "webview2-$versionSdk"

# 1. Componentes oficiales de Microsoft WebView2 (paquete NuGet firmado)
if (-not (Test-Path (Join-Path $sdk "lib\net462\Microsoft.Web.WebView2.Core.dll"))) {
    New-Item -ItemType Directory -Force $cache | Out-Null
    $zip = Join-Path $cache "webview2.zip"
    Write-Host "Descargando WebView2 SDK $versionSdk..."
    Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$versionSdk/microsoft.web.webview2.$versionSdk.nupkg" -OutFile $zip
    Expand-Archive $zip $sdk -Force
}
$core    = Join-Path $sdk "lib\net462\Microsoft.Web.WebView2.Core.dll"
$winforms = Join-Path $sdk "lib\net462\Microsoft.Web.WebView2.WinForms.dll"
$loader  = Join-Path $sdk "runtimes\win-x64\native\WebView2Loader.dll"
foreach ($dll in $core, $winforms, $loader) {
    if ((Get-AuthenticodeSignature $dll).Status -ne "Valid") { throw "Firma inválida en $dll" }
}

# 2. Ícono a partir del logo
$ico = Join-Path $cache "vigia.ico"
python -c "import sys;from PIL import Image;im=Image.open(sys.argv[1]).convert('RGBA');s=max(im.size);c=Image.new('RGBA',(s,s),(0,0,0,0));c.paste(im,((s-im.width)//2,(s-im.height)//2),im);c.save(sys.argv[2],sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])" (Join-Path $raiz "app\static\logo.png") $ico
if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el ícono" }

# 3. Compilar con el compilador de C# incluido en Windows (.NET Framework 4.x)
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$fw = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319"
$salida = Join-Path $raiz "descargas\VigiaIA.exe"
New-Item -ItemType Directory -Force (Split-Path $salida) | Out-Null

& $csc /nologo /target:winexe /platform:x64 /optimize+ /utf8output `
    "/out:$salida" "/win32icon:$ico" "/win32manifest:$(Join-Path $aqui 'app.manifest')" `
    "/reference:$core" "/reference:$winforms" `
    "/reference:$fw\System.Windows.Forms.dll" "/reference:$fw\System.Drawing.dll" `
    "/reference:$fw\System.Security.dll" "/reference:$fw\System.Web.Extensions.dll" `
    "/resource:$core,Microsoft.Web.WebView2.Core.dll" `
    "/resource:$winforms,Microsoft.Web.WebView2.WinForms.dll" `
    "/resource:$loader,WebView2Loader.dll" `
    (Join-Path $aqui "VigiaIA.cs") (Join-Path $aqui "Camaras.cs")
if ($LASTEXITCODE -ne 0) { throw "La compilación falló" }

$kb = [math]::Round((Get-Item $salida).Length / 1KB)
Write-Host "Listo: $salida ($kb KB)"

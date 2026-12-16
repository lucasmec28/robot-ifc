# Windows PowerShell 5.1. Instala somente para o usuário que executou o script.
[CmdletBinding()]
param(
    [switch]$Remover,
    [switch]$Compilar,
    [string]$RevitDir
)

$ErrorActionPreference = 'Stop'
$addInId = '547501da-d429-4fc3-8d3e-cc08dfb04619'
$className = 'RobotBarras.Importar'
$root = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'Autodesk\Revit\Addins\2024'
$target = Join-Path $root 'RobotBarras'
$dll = Join-Path $target 'RobotBarras.dll'
$manifest = Join-Path $root 'RobotBarras.addin'

function Get-Revit2024Path {
    if ($RevitDir) {
        $locations = @($RevitDir)
    } else {
        $reg = Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Autodesk\Revit\Autodesk Revit 2024' -ErrorAction SilentlyContinue
        $locations = @($reg.InstallationLocation, "$env:ProgramW6432\Autodesk\Revit 2024", "$env:ProgramFiles\Autodesk\Revit 2024")
    }
    foreach ($dir in $locations) {
        if (-not $dir) { continue }
        $api = Join-Path $dir 'RevitAPI.dll'
        $ui = Join-Path $dir 'RevitAPIUI.dll'
        if ([IO.File]::Exists($api) -and [IO.File]::Exists($ui) -and
            [Reflection.AssemblyName]::GetAssemblyName($api).Version.Major -eq 24 -and
            [Reflection.AssemblyName]::GetAssemblyName($ui).Version.Major -eq 24) {
            return $dir
        }
    }
    throw 'Não encontrei o Revit 2024. Se estiver em outra pasta, execute .\Instalar.ps1 -RevitDir "D:\Autodesk\Revit 2024" no PowerShell.'
}

function Build-RobotBarras([string]$dir, [string]$outputFile) {
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not [IO.File]::Exists($compiler)) { throw 'Instale o .NET Framework 4.8 ou use o pacote com a DLL compilada.' }
    $sources = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | ForEach-Object { $_.FullName })
    if (-not $sources.Count) { throw 'Não encontrei o código-fonte. Extraia todo o ZIP antes de instalar.' }
    $options = @(
        '/nologo', '/target:library', '/platform:x64', '/optimize+', '/codepage:65001',
        "/out:$outputFile", "/reference:$dir\RevitAPI.dll", "/reference:$dir\RevitAPIUI.dll",
        '/reference:System.dll,System.Core.dll,System.Windows.Forms.dll,System.Drawing.dll',
        '/reference:System.Xml.dll,System.Xml.Linq.dll'
    )
    $wpf = Join-Path (Split-Path -Parent $compiler) 'WPF\WindowsBase.dll'
    if ([IO.File]::Exists($wpf)) { $options += "/reference:$wpf" }
    Write-Host 'Compilando para o Revit 2024...'
    & $compiler @options @sources
    if ($LASTEXITCODE -ne 0) { throw 'Falha na compilação. Verifique as mensagens acima.' }
}

function Install-RobotBarras {
    if (Get-Process -Name Revit -ErrorAction SilentlyContinue) {
        throw 'Feche o Revit e tente novamente. Nenhum projeto foi alterado.'
    }
    foreach ($path in @($target, $dll, $manifest)) {
        if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "O caminho é um link. Verifique antes de prosseguir. $path"
        }
    }
    $existing = [IO.File]::Exists($manifest)
    if ($existing) {
        $old = New-Object Xml.XmlDocument
        $old.XmlResolver = $null
        $old.Load($manifest)
        $entry = $old.RevitAddIns.AddIn
        if ($old.SelectNodes('/RevitAddIns/AddIn').Count -ne 1 -or
            $entry.AddInId -ne $addInId -or $entry.FullClassName -ne $className -or $entry.Assembly -ne $dll) {
            throw "O manifesto pertence a outra instalação. Confira o arquivo antes de prosseguir. $manifest"
        }
    } elseif ([IO.File]::Exists($dll)) {
        throw "Encontrei uma DLL sem o manifesto do RobotBarras. Confira o arquivo antes de prosseguir. $dll"
    }
    if ($Remover) {
        if ($existing) {
            [IO.File]::Delete($dll)
            [IO.File]::Delete($manifest)
            if ([IO.Directory]::Exists($target) -and [IO.Directory]::GetFileSystemEntries($target).Length -eq 0) {
                [IO.Directory]::Delete($target)
            }
        }
        Write-Host 'RobotBarras removido para o usuário atual. Os projetos permanecem intactos.'
        return
    }
    $dir = Get-Revit2024Path
    $source = Join-Path $PSScriptRoot 'RobotBarras.dll'
    $stage = Join-Path $target ([Guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($stage)
    $newDll = Join-Path $stage 'RobotBarras.dll'
    $newManifest = Join-Path $stage 'RobotBarras.addin'
    $oldDll = Join-Path $stage 'anterior.dll'
    $oldManifest = Join-Path $stage 'anterior.addin'
    try {
        if ($Compilar -or -not [IO.File]::Exists($source)) {
            Build-RobotBarras $dir $newDll
        } else {
            [IO.File]::Copy($source, $newDll)
        }
        if ([Reflection.AssemblyName]::GetAssemblyName($newDll).Name -ne 'RobotBarras') {
            throw 'A DLL fornecida não corresponde ao RobotBarras.'
        }
        [xml]$xml = @"
<?xml version="1.0" encoding="utf-8"?>
<RevitAddIns>
  <AddIn Type="Command">
    <Assembly>arquivo</Assembly>
    <AddInId>$addInId</AddInId>
    <FullClassName>$className</FullClassName>
    <Text>Robot - Importar barras</Text>
    <Description>Importa barras do Robot IFC com os tipos estruturais do projeto.</Description>
    <VendorId>RIFC</VendorId>
    <VendorDescription>Robot IFC</VendorDescription>
  </AddIn>
</RevitAddIns>
"@
        $xml.RevitAddIns.AddIn.Assembly = $dll
        $xml.Save($newManifest)
        if ([IO.File]::Exists($dll)) {
            [IO.File]::Replace($newDll, $dll, $oldDll)
        } else {
            [IO.File]::Move($newDll, $dll)
        }
        try {
            if ($existing) { [IO.File]::Replace($newManifest, $manifest, $oldManifest) }
            else { [IO.File]::Move($newManifest, $manifest) }
        } catch {
            if ([IO.File]::Exists($oldDll)) { [IO.File]::Replace($oldDll, $dll, $newDll) }
            elseif (-not $existing) { [IO.File]::Delete($dll) }
            throw
        }
        [IO.File]::Delete($oldDll)
        [IO.File]::Delete($oldManifest)
    } finally {
        [IO.File]::Delete($newDll)
        [IO.File]::Delete($newManifest)
        if ([IO.Directory]::GetFileSystemEntries($stage).Length -eq 0) { [IO.Directory]::Delete($stage) }
    }
    Write-Host 'Instalação concluída para o usuário atual.'
    Write-Host "Manifesto: $manifest"
    Write-Host 'A DLL não possui assinatura digital. O Revit pode solicitar confirmação ao abrir.'
    Write-Host 'No Revit 2024, abra um projeto e acesse Complementos > Ferramentas externas > Robot - Importar barras.'
}

try {
    Install-RobotBarras
} catch {
    Write-Host ("Erro ao executar o RobotBarras. " + $_.Exception.Message) -ForegroundColor Red
    exit 1
}

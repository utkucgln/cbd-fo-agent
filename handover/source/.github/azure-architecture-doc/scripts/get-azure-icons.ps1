[CmdletBinding(DefaultParameterSetName = 'Copy')]
param(
    [Parameter(ParameterSetName = 'Copy', Mandatory)][string]$Destination,
    [Parameter(ParameterSetName = 'Copy', Mandatory)][string[]]$Names,
    [Parameter(ParameterSetName = 'Find', Mandatory)][string]$Find,
    [string]$Version = 'V24'
)
# Copies official Azure architecture icons (unmodified) into a doc folder using short names from icon-map.json.
$ErrorActionPreference = 'Stop'
$cache = Join-Path ([IO.Path]::GetTempPath()) "azure_icons_$Version"
$zip = "$cache.zip"
$iconRoot = Join-Path $cache 'Azure_Public_Service_Icons\Icons'
if (-not (Test-Path $iconRoot)) {
    if (-not (Test-Path $zip)) {
        Invoke-WebRequest -Uri "https://arch-center.azureedge.net/icons/Azure_Public_Service_Icons_$Version.zip" -OutFile $zip
    }
    Expand-Archive -Path $zip -DestinationPath $cache -Force
}

if ($PSCmdlet.ParameterSetName -eq 'Find') {
    Get-ChildItem $iconRoot -Recurse -Filter *.svg |
        Where-Object { $_.BaseName -match $Find } |
        ForEach-Object { $_.FullName.Substring($iconRoot.Length + 1).Replace('\', '/') } |
        Sort-Object -Unique
    return
}

$map = Get-Content (Join-Path $PSScriptRoot '..\assets\icon-map.json') -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
foreach ($name in $Names) {
    # Accept either a short name from icon-map.json or "short=relative/path.svg" for icons found with -Find.
    $short, $relative = $name -split '=', 2
    if (-not $relative) { $relative = $map.$short }
    if (-not $relative) { throw "Unknown icon '$short'. Run with -Find <keyword> and pass short=relative/path.svg." }
    $source = Join-Path $iconRoot $relative
    if (-not (Test-Path -LiteralPath $source)) { throw "Icon file not found: $relative" }
    Copy-Item -LiteralPath $source -Destination (Join-Path $Destination "$short.svg") -Force
    Write-Host "copied $short.svg"
}

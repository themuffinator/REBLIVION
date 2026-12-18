[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$SteamRereleasePath = "C:\Program Files (x86)\Steam\steamapps\common\Quake 2\rerelease",
    [string]$ExecutableName = "quake2ex_steam.exe",
    [string]$Game = "reblivion",
    [int]$Developer = 1,
    [string]$GameMap = "",
    [switch]$Deathmatch,
    [switch]$Coop,
    [int]$MaxClients = 0,
    [string[]]$ExtraArgs = @(),
    [switch]$Wait,
    [switch]$DryRun,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$IgnoredArgs = @()
)

$ErrorActionPreference = "Stop"

function Format-WindowsArgument {
    param([string]$Value)

    if ($null -eq $Value -or $Value.Length -eq 0) {
        return '""'
    }

    if ($Value -notmatch '[\s"\*\?]') {
        return $Value
    }

    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}

$executablePath = [System.IO.Path]::Combine($SteamRereleasePath, $ExecutableName)
if (-not $DryRun -and -not (Test-Path -LiteralPath $executablePath)) {
    throw "Quake II Rerelease executable not found: $executablePath"
}

$launchArgs = [System.Collections.Generic.List[string]]::new()
$launchArgs.Add("+set")
$launchArgs.Add("game")
$launchArgs.Add($Game)
$launchArgs.Add("+set")
$launchArgs.Add("developer")
$launchArgs.Add("$Developer")

if (-not [string]::IsNullOrWhiteSpace($GameMap)) {
    $dmValue = if ($Deathmatch) { "1" } else { "0" }
    $coopValue = if ($Coop) { "1" } else { "0" }
    $clientsValue = if ($MaxClients -gt 0) {
        "$MaxClients"
    }
    elseif ($Deathmatch) {
        "8"
    }
    else {
        "1"
    }

    $launchArgs.Add("+set")
    $launchArgs.Add("deathmatch")
    $launchArgs.Add($dmValue)
    $launchArgs.Add("+set")
    $launchArgs.Add("coop")
    $launchArgs.Add($coopValue)
    $launchArgs.Add("+set")
    $launchArgs.Add("maxclients")
    $launchArgs.Add($clientsValue)
    $launchArgs.Add("+gamemap")
    $launchArgs.Add($GameMap)
}

foreach ($extraArg in $ExtraArgs) {
    if (-not [string]::IsNullOrEmpty($extraArg)) {
        $launchArgs.Add($extraArg)
    }
}

$argumentString = ($launchArgs | ForEach-Object { Format-WindowsArgument $_ }) -join " "

if ($DryRun) {
    Write-Output ("EXE: {0}" -f $executablePath)
    Write-Output ("CWD: {0}" -f $SteamRereleasePath)
    Write-Output ("ARGS: {0}" -f $argumentString)
    exit 0
}

$startParams = @{
    FilePath         = $executablePath
    WorkingDirectory = $SteamRereleasePath
    ArgumentList     = $argumentString
}

if ($Wait) {
    $startParams["Wait"] = $true
}

Start-Process @startParams
Write-Host ("Launched {0} {1}" -f $ExecutableName, $argumentString)

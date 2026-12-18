param(
    [string]$WorkspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$Configuration = "Release",
    [ValidateSet("x64")]
    [string]$Platform = "x64",
    [string]$BinaryName = "game_x64.dll",
    [string]$StageFolderName = "reblivion",
    [string]$VersionFileRelativePath = "VERSION",
    [string]$ReadmeRelativePath = "docs\release-readme.html",
    [string]$DistRelativePath = "dist",
    [string]$ReleaseVersion = "",
    [string]$ReleaseTag = "",
    [string]$NotesFile = "",
    [string]$Repository = "",
    [switch]$SkipBuild,
    [switch]$Publish,
    [switch]$Draft,
    [switch]$Prerelease
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Get-GitValue {
    param(
        [string]$WorkspacePath,
        [string[]]$Arguments,
        [string]$Fallback
    )

    try {
        $result = (& git -C $WorkspacePath @Arguments 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $result) {
            return $result
        }
    }
    catch {
    }

    return $Fallback
}

function Test-GitDirty {
    param(
        [string]$WorkspacePath
    )

    try {
        $status = & git -C $WorkspacePath status --porcelain --untracked-files=no 2>$null
        if ($LASTEXITCODE -eq 0 -and $status) {
            return $true
        }
    }
    catch {
    }

    return $false
}

function Invoke-PythonScript {
    param(
        [string]$WorkspacePath,
        [string[]]$ScriptArguments
    )

    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        & $pythonCommand.Source @ScriptArguments | Out-Host
        return $LASTEXITCODE
    }

    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        & $pyLauncher.Source -3 @ScriptArguments | Out-Host
        return $LASTEXITCODE
    }

    throw "Neither python nor py was found in PATH."
}

function New-ZipArchive {
    param(
        [string]$SourceDirectory,
        [string]$ArchivePath,
        [bool]$IncludeBaseDirectory = $true
    )

    if (Test-Path $ArchivePath) {
        Remove-Item -Force $ArchivePath
    }

    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $SourceDirectory,
        $ArchivePath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $IncludeBaseDirectory
    )

    if (-not (Test-Path $ArchivePath)) {
        throw "Failed to create archive: $ArchivePath"
    }
}

function Assert-ZipContainsEntries {
    param(
        [string]$ArchivePath,
        [string[]]$RequiredEntries
    )

    $zip = [System.IO.Compression.ZipFile]::OpenRead($ArchivePath)
    try {
        $entryMap = @{}
        foreach ($entry in $zip.Entries) {
            $normalized = $entry.FullName.Replace('\', '/')
            $entryMap[$normalized] = $entry.Length
        }

        foreach ($required in $RequiredEntries) {
            if (-not $entryMap.ContainsKey($required)) {
                throw "Archive $ArchivePath is missing required entry: $required"
            }
            if ($entryMap[$required] -le 0) {
                throw "Archive $ArchivePath has empty required entry: $required"
            }
        }
    }
    finally {
        $zip.Dispose()
    }
}

$workspacePath = (Resolve-Path $WorkspaceRoot).Path
$versionFilePath = Join-Path $workspacePath $VersionFileRelativePath
$readmePath = Join-Path $workspacePath $ReadmeRelativePath
$releaseBannerPath = Join-Path $workspacePath "docs\assets\reblivion-banner.png"
$nrcSupportRoot = Join-Path $workspacePath "editor\netradiant-custom"
$tbSupportRoot = Join-Path $workspacePath "editor\trenchbroom"
$vibeSupportRoot = Join-Path $workspacePath "editor\viberadiant"
$levelDesignReadmePath = Join-Path $workspacePath "editor\README-REBLIVION-LEVELDESIGN.txt"
$editorDefsGeneratorPath = Join-Path $workspacePath "tools\generate_reblivion_entity_defs.py"
$buildScriptPath = Join-Path $workspacePath "tools\build_game.ps1"
$pakScriptPath = Join-Path $workspacePath "tools\make_pak.py"
$packSourcePath = Join-Path $workspacePath "pack"
$packMapDbPath = Join-Path $packSourcePath "mapdb.json"
$packMusicPath = Join-Path $packSourcePath "music"
$packVideoPath = Join-Path $packSourcePath "video"
$binaryPath = Join-Path $workspacePath $BinaryName
$distRoot = Join-Path $workspacePath $DistRelativePath
$publishDir = Join-Path $distRoot "release"
$stageRoot = Join-Path $distRoot "windows-x64"
$stageDir = Join-Path $stageRoot $StageFolderName
$nrcStageRoot = Join-Path $distRoot "netradiant-custom"
$tbStageRoot = Join-Path $distRoot "trenchbroom"
$vibeStageRoot = Join-Path $distRoot "viberadiant"
$levelDesignStageRoot = Join-Path $distRoot "leveldesign"
$stageAssetsPath = Join-Path $stageDir "assets"
$stageMusicPath = Join-Path $stageDir "music"
$stageVideoPath = Join-Path $stageDir "video"
$pakPath = Join-Path $stageDir "pak0.pak"
$versionInfoPath = Join-Path $stageDir "VERSION.txt"
$notesPath = if ($NotesFile) { $NotesFile } else { Join-Path $stageRoot "release-notes.md" }
$musicTrackNames = @(
    "track32.ogg",
    "track33.ogg",
    "track34.ogg",
    "track35.ogg",
    "track36.ogg",
    "track37.ogg",
    "track38.ogg",
    "track39.ogg"
)
$introVideoNames = @(
    "obintro.cin",
    "obintro.ogv",
    "obintro.srt",
    "obintro_de.srt",
    "obintro_es.srt",
    "obintro_fr.srt",
    "obintro_it.srt",
    "obintro_ru.srt"
)

if (-not (Test-Path $versionFilePath)) {
    throw "Missing VERSION file: $versionFilePath"
}
if (-not (Test-Path $readmePath)) {
    throw "Missing release readme: $readmePath"
}
if (-not (Test-Path $releaseBannerPath)) {
    throw "Missing release banner: $releaseBannerPath"
}
if (-not (Test-Path $nrcSupportRoot)) {
    throw "Missing NRC support directory: $nrcSupportRoot"
}
if (-not (Test-Path $tbSupportRoot)) {
    throw "Missing TrenchBroom support directory: $tbSupportRoot"
}
if (-not (Test-Path $levelDesignReadmePath)) {
    throw "Missing level-design readme: $levelDesignReadmePath"
}
if (-not (Test-Path $editorDefsGeneratorPath)) {
    throw "Missing editor definition generator: $editorDefsGeneratorPath"
}
if (-not (Test-Path $buildScriptPath)) {
    throw "Missing build script: $buildScriptPath"
}
if (-not (Test-Path $pakScriptPath)) {
    throw "Missing pak build script: $pakScriptPath"
}
if (-not (Test-Path $packSourcePath)) {
    throw "Missing pack source directory: $packSourcePath"
}
if (-not (Test-Path $packMapDbPath)) {
    throw "Missing Oblivion mapdb: $packMapDbPath"
}

foreach ($musicTrackName in $musicTrackNames) {
    $musicTrackPath = Join-Path $packMusicPath $musicTrackName
    if (-not (Test-Path $musicTrackPath)) {
        throw "Missing Oblivion soundtrack asset: $musicTrackPath"
    }
}

foreach ($introVideoName in $introVideoNames) {
    $introVideoPath = Join-Path $packVideoPath $introVideoName
    if (-not (Test-Path $introVideoPath)) {
        throw "Missing Oblivion intro asset: $introVideoPath"
    }
}

$hasVibeSupport = (Test-Path $vibeSupportRoot) -and (@(Get-ChildItem -Path $vibeSupportRoot -Recurse -File -ErrorAction SilentlyContinue).Count -gt 0)

$baseVersion = (Get-Content $versionFilePath -Raw).Trim()
if ($baseVersion -notmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
    throw "VERSION must contain semantic version text like 0.1.0"
}

if (-not $ReleaseVersion) {
    if ($ReleaseTag -match '^v((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))$') {
        $ReleaseVersion = $Matches[1]
    }
    else {
        $ReleaseVersion = $baseVersion
    }
}

if ($ReleaseVersion -notmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
    throw "ReleaseVersion must be MAJOR.MINOR.PATCH (for example 0.1.0), got: $ReleaseVersion"
}

if (-not $ReleaseTag) {
    $ReleaseTag = "v$ReleaseVersion"
}

if ($ReleaseTag -notmatch '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') {
    throw "ReleaseTag must be vMAJOR.MINOR.PATCH (for example v0.1.0), got: $ReleaseTag"
}

$commitShort = Get-GitValue -WorkspacePath $workspacePath -Arguments @("rev-parse", "--short=8", "HEAD") -Fallback "nogit"
$commitFull = Get-GitValue -WorkspacePath $workspacePath -Arguments @("rev-parse", "HEAD") -Fallback "unknown"
$isDirty = Test-GitDirty -WorkspacePath $workspacePath
$buildTimestampUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

$archiveName = "reblivion-windows-x64-{0}.zip" -f $ReleaseTag
$archivePath = Join-Path $distRoot $archiveName
$nrcArchiveName = "reblivion-netradiant-custom-{0}.zip" -f $ReleaseTag
$nrcArchivePath = Join-Path $distRoot $nrcArchiveName
$tbArchiveName = "reblivion-trenchbroom-{0}.zip" -f $ReleaseTag
$tbArchivePath = Join-Path $distRoot $tbArchiveName
$vibeArchiveName = "reblivion-viberadiant-{0}.zip" -f $ReleaseTag
$vibeArchivePath = Join-Path $distRoot $vibeArchiveName
$levelDesignArchiveName = "reblivion-leveldesign-{0}.zip" -f $ReleaseTag
$levelDesignArchivePath = Join-Path $distRoot $levelDesignArchiveName

if (-not $SkipBuild) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $buildScriptPath `
        -WorkspaceRoot $workspacePath `
        -Configuration $Configuration `
        -Platform $Platform

    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

if (-not (Test-Path $binaryPath)) {
    throw "Built binary not found: $binaryPath"
}

if (Test-Path $stageRoot) {
    Remove-Item -Recurse -Force $stageRoot
}

New-Item -ItemType Directory -Force -Path $stageDir | Out-Null
New-Item -ItemType Directory -Force -Path $stageAssetsPath | Out-Null
New-Item -ItemType Directory -Force -Path $stageMusicPath | Out-Null
New-Item -ItemType Directory -Force -Path $stageVideoPath | Out-Null

Copy-Item -Force $binaryPath (Join-Path $stageDir $BinaryName)
Copy-Item -Force $packMapDbPath (Join-Path $stageDir "mapdb.json")
Copy-Item -Force $readmePath (Join-Path $stageDir "README.html")
Copy-Item -Force $releaseBannerPath (Join-Path $stageAssetsPath "reblivion-banner.png")
foreach ($musicTrackName in $musicTrackNames) {
    Copy-Item -Force (Join-Path $packMusicPath $musicTrackName) (Join-Path $stageMusicPath $musicTrackName)
}
foreach ($introVideoName in $introVideoNames) {
    Copy-Item -Force (Join-Path $packVideoPath $introVideoName) (Join-Path $stageVideoPath $introVideoName)
}

$versionInfo = @(
    "REBLIVION Windows x64 Release",
    "Version: $ReleaseVersion",
    "Release Tag: $ReleaseTag",
    "Built At (UTC): $buildTimestampUtc",
    "Commit: $commitFull",
    "Commit Short: $commitShort",
    "Working Tree Dirty: $isDirty",
    "Platform: windows-x64",
    "Binary: $BinaryName",
    "Archive: $archiveName"
) -join [Environment]::NewLine
Set-Content -Path $versionInfoPath -Value $versionInfo -Encoding ASCII

$defsExitCode = Invoke-PythonScript -WorkspacePath $workspacePath -ScriptArguments @(
    $editorDefsGeneratorPath
)
if ($defsExitCode -ne 0) {
    exit $defsExitCode
}

$pakExitCode = Invoke-PythonScript -WorkspacePath $workspacePath -ScriptArguments @(
    $pakScriptPath,
    $packSourcePath,
    $pakPath,
    "--exclude",
    "music",
    "--exclude",
    "video"
)
if ($pakExitCode -ne 0) {
    exit $pakExitCode
}

New-Item -ItemType Directory -Force -Path $distRoot | Out-Null

foreach ($dir in @($nrcStageRoot, $tbStageRoot, $vibeStageRoot, $levelDesignStageRoot, $publishDir)) {
    if (Test-Path $dir) {
        Remove-Item -Recurse -Force $dir
    }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

Copy-Item -Recurse -Force (Join-Path $nrcSupportRoot "*") $nrcStageRoot
Copy-Item -Recurse -Force (Join-Path $tbSupportRoot "*") $tbStageRoot
if ($hasVibeSupport) {
    Copy-Item -Recurse -Force (Join-Path $vibeSupportRoot "*") $vibeStageRoot
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
New-ZipArchive -SourceDirectory $stageDir -ArchivePath $archivePath -IncludeBaseDirectory $true
New-ZipArchive -SourceDirectory $nrcStageRoot -ArchivePath $nrcArchivePath -IncludeBaseDirectory $false
New-ZipArchive -SourceDirectory $tbStageRoot -ArchivePath $tbArchivePath -IncludeBaseDirectory $false
if ($hasVibeSupport) {
    New-ZipArchive -SourceDirectory $vibeStageRoot -ArchivePath $vibeArchivePath -IncludeBaseDirectory $false
}

Copy-Item -Force $levelDesignReadmePath (Join-Path $levelDesignStageRoot "README-REBLIVION-LEVELDESIGN.txt")
Copy-Item -Force $nrcArchivePath (Join-Path $levelDesignStageRoot $nrcArchiveName)
Copy-Item -Force $tbArchivePath (Join-Path $levelDesignStageRoot $tbArchiveName)
if ($hasVibeSupport) {
    Copy-Item -Force $vibeArchivePath (Join-Path $levelDesignStageRoot $vibeArchiveName)
}
New-ZipArchive -SourceDirectory $levelDesignStageRoot -ArchivePath $levelDesignArchivePath -IncludeBaseDirectory $false

$requiredMainEntries = @(
    "$StageFolderName/$BinaryName",
    "$StageFolderName/mapdb.json",
    "$StageFolderName/pak0.pak",
    "$StageFolderName/README.html",
    "$StageFolderName/VERSION.txt",
    "$StageFolderName/assets/reblivion-banner.png"
)
foreach ($musicTrackName in $musicTrackNames) {
    $requiredMainEntries += "$StageFolderName/music/$musicTrackName"
}
foreach ($introVideoName in $introVideoNames) {
    $requiredMainEntries += "$StageFolderName/video/$introVideoName"
}
Assert-ZipContainsEntries -ArchivePath $archivePath -RequiredEntries $requiredMainEntries

$requiredLevelDesignEntries = @(
    "README-REBLIVION-LEVELDESIGN.txt",
    $nrcArchiveName,
    $tbArchiveName
)
if ($hasVibeSupport) {
    $requiredLevelDesignEntries += $vibeArchiveName
}
Assert-ZipContainsEntries -ArchivePath $levelDesignArchivePath -RequiredEntries $requiredLevelDesignEntries

$publishedArchivePath = Join-Path $publishDir $archiveName
$publishedLevelDesignPath = Join-Path $publishDir $levelDesignArchiveName
Copy-Item -Force $archivePath $publishedArchivePath
Copy-Item -Force $levelDesignArchivePath $publishedLevelDesignPath

$archiveHash = (Get-FileHash -Algorithm SHA256 $publishedArchivePath).Hash.ToLowerInvariant()
$levelDesignArchiveHash = (Get-FileHash -Algorithm SHA256 $publishedLevelDesignPath).Hash.ToLowerInvariant()
$nrcArchiveHash = (Get-FileHash -Algorithm SHA256 $nrcArchivePath).Hash.ToLowerInvariant()
$tbArchiveHash = (Get-FileHash -Algorithm SHA256 $tbArchivePath).Hash.ToLowerInvariant()
$vibeArchiveHash = if ($hasVibeSupport) { (Get-FileHash -Algorithm SHA256 $vibeArchivePath).Hash.ToLowerInvariant() } else { "" }

$checksumEntries = @(
    @{ Name = $levelDesignArchiveName; Hash = $levelDesignArchiveHash },
    @{ Name = $archiveName; Hash = $archiveHash }
) | Sort-Object -Property Name

$checksumLines = foreach ($entry in $checksumEntries) {
    "{0}  {1}" -f $entry.Hash, $entry.Name
}
$checksumsPath = Join-Path $publishDir "SHA256SUMS.txt"
[System.IO.File]::WriteAllText(
    $checksumsPath,
    (($checksumLines -join "`n") + "`n"),
    [System.Text.UTF8Encoding]::new($false)
)

if (-not $NotesFile) {
    $fallbackNotes = @(
        "## REBLIVION $ReleaseTag",
        "",
        "- **Version**: ``$ReleaseVersion`` (``$ReleaseTag``)",
        "- **Commit**: ``$commitFull``",
        "- **Built at (UTC)**: ``$buildTimestampUtc``",
        "",
        "### SHA-256 Checksums",
        "",
        '```text',
        ($checksumLines -join "`n"),
        '```'
    ) -join "`n"
    [System.IO.File]::WriteAllText($notesPath, $fallbackNotes + "`n", [System.Text.UTF8Encoding]::new($false))
}

if ($Publish) {
    $ghCommand = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $ghCommand) {
        throw "GitHub CLI (gh) was not found in PATH."
    }

    $ghRepoArgs = @()
    if ($Repository) {
        $ghRepoArgs += @("--repo", $Repository)
    }

    Push-Location $workspacePath
    try {
        & $ghCommand.Source @ghRepoArgs release view $ReleaseTag *> $null
        $releaseExists = $LASTEXITCODE -eq 0

        if ($releaseExists) {
            & $ghCommand.Source @ghRepoArgs release edit $ReleaseTag --title "REBLIVION $ReleaseTag" --notes-file $notesPath
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

            & $ghCommand.Source @ghRepoArgs release upload $ReleaseTag $publishedArchivePath $publishedLevelDesignPath $checksumsPath --clobber
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
        else {
            $createArgs = @(
                "release", "create", $ReleaseTag,
                $publishedArchivePath, $publishedLevelDesignPath, $checksumsPath,
                "--title", "REBLIVION $ReleaseTag",
                "--notes-file", $notesPath
            )
            if ($Draft) { $createArgs += "--draft" }
            if ($Prerelease) { $createArgs += "--prerelease" }

            & $ghCommand.Source @ghRepoArgs @createArgs
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
    }
    finally {
        Pop-Location
    }
}

if ($env:GITHUB_OUTPUT) {
    Add-Content -Path $env:GITHUB_OUTPUT -Value "archive_path=$publishedArchivePath"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "archive_name=$archiveName"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "archive_sha256=$archiveHash"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "leveldesign_archive_path=$publishedLevelDesignPath"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "leveldesign_archive_name=$levelDesignArchiveName"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "leveldesign_archive_sha256=$levelDesignArchiveHash"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "checksums_path=$checksumsPath"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "publish_dir=$publishDir"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "release_tag=$ReleaseTag"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "release_version=$ReleaseVersion"
}

Write-Host "Created $publishedArchivePath"
Write-Host "SHA256 $archiveHash"
Write-Host "Created $publishedLevelDesignPath"
Write-Host "SHA256 $levelDesignArchiveHash"
Write-Host "Created $checksumsPath"
if ($hasVibeSupport) {
    Write-Host "Included VibeRadiant pack ($vibeArchiveName, SHA256 $vibeArchiveHash)"
}
if ($Publish) {
    Write-Host "Published $ReleaseTag"
}

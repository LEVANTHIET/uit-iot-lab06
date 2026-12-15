param(
    [Parameter(Mandatory = $false)]
    [string]$ProjectPath = (Get-Location).Path,

    [Parameter(Mandatory = $false)]
    [ValidateSet("auto", "python-iot-ai", "web-js-ui", "cpp-embedded")]
    [string]$Profile = "auto",

    [Parameter(Mandatory = $false)]
    [int]$MaxFileLines = 350,

    [Parameter(Mandatory = $false)]
    [int]$MaxFunctionLines = 50,

    [Parameter(Mandatory = $false)]
    [int]$MaxComplexity = 10,

    [Parameter(Mandatory = $false)]
    [switch]$SkipTests
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

$violations = New-Object System.Collections.Generic.List[PSObject]

function Add-Violation {
    param(
        [string]$Rule,
        [string]$File,
        [int]$Line,
        [string]$Cause,
        [string]$Action
    )
    $violations.Add([PSCustomObject]@{
        Rule   = $Rule
        File   = $File
        Line   = $Line
        Cause  = $Cause
        Action = $Action
    })
}

$resolvedPath = (Resolve-Path -LiteralPath $ProjectPath).Path
Write-Host "=== [TRUST PYRAMID VERIFIER] Đang kiểm định: $resolvedPath ===" -ForegroundColor Cyan

# Tự động nhận diện Profile nếu chọn auto
if ($Profile -eq "auto") {
    if (Test-Path (Join-Path $resolvedPath "requirements.txt")) {
        $Profile = "python-iot-ai"
    } elseif (Test-Path (Join-Path $resolvedPath "package.json")) {
        $Profile = "web-js-ui"
    } elseif ((Get-ChildItem -Path $resolvedPath -Include *.cpp,*.cc,*.hpp,*.h -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        $Profile = "cpp-embedded"
    } elseif ((Get-ChildItem -Path $resolvedPath -Include *.py -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        $Profile = "python-iot-ai"
    } else {
        $Profile = "web-js-ui"
    }
}
Write-Host "-> Profile kích hoạt: $Profile" -ForegroundColor DarkCyan

# Lấy danh sách file mã nguồn (bỏ qua các thư mục môi trường/build)
$excludeDirsPattern = '(\\|/)(\.git|\.venv|\.venv_py\d+|venv|node_modules|dist|build|out|__pycache__|BaoCao_TaiNguyen|\.pytest_cache)(\\|/|$)'
$codeExtensions = @(".py", ".js", ".ts", ".jsx", ".tsx", ".mjs", ".cpp", ".cc", ".c", ".hpp", ".h")

$sourceFiles = @(Get-ChildItem -Path $resolvedPath -File -Recurse -ErrorAction SilentlyContinue | Where-Object {
    ($codeExtensions -contains $_.Extension.ToLower()) -and ($_.FullName -notmatch $excludeDirsPattern)
})

# Danh sách thư viện chuẩn Python phổ biến để đối chiếu Local-Prod Dependency Parity
$pythonStdLib = @(
    "abc","argparse","asyncio","base64","bisect","builtins","collections","concurrent","ConfigParser",
    "contextlib","copy","csv","ctypes","dataclasses","datetime","decimal","difflib","enum","errno",
    "faulthandler","fnmatch","fractions","functools","gc","getpass","gettext","glob","gzip","hashlib",
    "heapq","hmac","html","http","importlib","inspect","io","ipaddress","itertools","json","keyword",
    "linecache","locale","logging","lzma","math","mimetypes","multiprocessing","numbers","operator",
    "os","pathlib","pickle","pkgutil","platform","plistlib","pprint","profile","pstats","queue",
    "quopri","random","re","reprlib","resource","sched","secrets","select","selectors","shelve",
    "shlex","shutil","signal","site","smtplib","socket","socketserver","sqlite3","ssl","stat",
    "statistics","string","stringprep","struct","subprocess","sys","sysconfig","syslog","tarfile",
    "tempfile","textwrap","threading","time","timeit","tkinter","token","tokenize","tomllib","trace",
    "traceback","tracemalloc","tty","turtle","types","typing","unicodedata","unittest","urllib",
    "uuid","venv","warnings","wave","weakref","webbrowser","winreg","winsound","wsgiref","xml",
    "xmlrpc","zipapp","zipfile","zipimport","zlib","__future__"
)

# Đọc danh sách package từ requirements.txt nếu có
$declaredPyPackages = @()
$reqFile = Join-Path $resolvedPath "requirements.txt"
if (Test-Path $reqFile) {
    $reqLines = Get-Content -LiteralPath $reqFile -Encoding UTF8
    foreach ($rLine in $reqLines) {
        $cleanReq = ($rLine -replace '#.*$', '').Trim()
        if ($cleanReq -match '^([a-zA-Z0-9_\-\.]+)') {
            $pkgName = $Matches[1].ToLower() -replace '-', '_'
            $declaredPyPackages += $pkgName
            # Ánh xạ một số tên package phổ biến sang tên import
            if ($pkgName -eq "opencv_python" -or $pkgName -eq "opencv_contrib_python") { $declaredPyPackages += "cv2" }
            if ($pkgName -eq "pillow") { $declaredPyPackages += "pil" }
            if ($pkgName -eq "scikit_learn") { $declaredPyPackages += "sklearn" }
            if ($pkgName -eq "pyyaml") { $declaredPyPackages += "yaml" }
            if ($pkgName -eq "beautifulsoup4") { $declaredPyPackages += "bs4" }
            if ($pkgName -eq "pyserial") { $declaredPyPackages += "serial" }
            if ($pkgName -eq "paho_mqtt") { $declaredPyPackages += "paho" }
        }
    }
}

# Tên các module nội bộ trong dự án
$localModuleNames = @($sourceFiles | ForEach-Object { [System.IO.Path]::GetFileNameWithoutExtension($_.Name).ToLower() })
$localDirNames = @(Get-ChildItem -Path $resolvedPath -Directory -Recurse -ErrorAction SilentlyContinue | Where-Object {
    $_.FullName -notmatch $excludeDirsPattern
} | ForEach-Object { $_.Name.ToLower() })

foreach ($file in $sourceFiles) {
    $relPath = $file.FullName.Substring($resolvedPath.Length).TrimStart('\', '/')
    $relPathNormalized = $relPath -replace '\\', '/'
    $lines = @(Get-Content -LiteralPath $file.FullName -Encoding UTF8)
    $ext = $file.Extension.ToLower()

    # 1. Kiểm tra kích thước file (Anti-Code-Debt)
    if ($lines.Count -gt $MaxFileLines) {
        Add-Violation `
            -Rule "ANTI-DEBT-FILE-SIZE" `
            -File $relPath `
            -Line 1 `
            -Cause "File có $($lines.Count) dòng, vượt ngưỡng tối đa cho phép ($MaxFileLines dòng) gây tích tụ Code Debt." `
            -Action "Chia nhỏ file '$relPath' thành các module/component có trách nhiệm đơn lẻ (Single Responsibility)."
    }

    $inFunc = $false
    $funcName = ""
    $funcStartLine = 0
    $funcIndent = 0
    $funcComplexity = 1
    $commentedCodeStreak = 0

    for ($i = 0; $i -lt $lines.Count; $i++) {
        $lineNum = $i + 1
        $line = [string]$lines[$i]
        $trimmed = $line.Trim()

        # 2. Chốt 1: Anti-Bypass Check (Chặn tắt Linter)
        if ($line -match '(#\s*noqa\b|#\s*type:\s*ignore\b|//\s*eslint-disable|/\*\s*eslint-disable|//\s*NOLINT|\bNOLINTNEXTLINE\b)') {
            Add-Violation `
                -Rule "ANTI-BYPASS-LINTER" `
                -File $relPath `
                -Line $lineNum `
                -Cause "Phát hiện thẻ vô hiệu hóa Linter ('$($Matches[1])'). AI không được phép tắt chốt kiểm tra để lách luật." `
                -Action "Xóa thẻ '$($Matches[1])' và sửa trực tiếp nguyên nhân gốc rễ (root cause) của lỗi."
        }

        # 3. Chốt 2: Local-Production Parity (Chặn đường dẫn cứng máy cá nhân)
        if ($line -match '(?i)([''"])([a-z]:\\\\users\\\\|c:/users/|/home/[a-z0-9_\-]+/|/users/[a-z0-9_\-]+/)' ) {
            Add-Violation `
                -Rule "LOCAL-PROD-HARDCODED-PATH" `
                -File $relPath `
                -Line $lineNum `
                -Cause "Phát hiện đường dẫn tuyệt đối của máy cá nhân trong code. Code sẽ crash ngay khi chạy trên Production hoặc máy khác." `
                -Action "Sử dụng biến môi trường (os.getenv / process.env) hoặc đường dẫn tương đối đa nền tảng (pathlib.Path / path.join)."
        }

        # 4. Chốt 3: Anti-Code-Debt (Phát hiện code cũ bị comment-out)
        if ($trimmed -match '^(#|//)\s*(def\s+\w+\(|class\s+\w+|import\s+\w+|from\s+\w+\s+import|function\s+\w+\(|const\s+\w+\s*=|let\s+\w+\s*=|if\s*\(.+\)\s*\{|return\s+.+;)') {
            $commentedCodeStreak++
            if ($commentedCodeStreak -ge 2) {
                Add-Violation `
                    -Rule "ANTI-DEBT-ZOMBIE-CODE" `
                    -File $relPath `
                    -Line $lineNum `
                    -Cause "Phát hiện khối mã nguồn cũ bị comment-out ('cỏ dại' làm nhiễu ngữ cảnh của AI)." `
                    -Action "Xóa hoàn toàn đoạn code bị comment-out. Lịch sử mã nguồn đã được Git lưu giữ."
                $commentedCodeStreak = 0
            }
        } elseif (-not [string]::IsNullOrWhiteSpace($trimmed)) {
            $commentedCodeStreak = 0
        }

        # 5. Chốt 4: Architecture Boundary & Dependency Check theo ngôn ngữ
        if ($ext -eq ".py") {
            # Kiểm tra import trong Python
            if ($trimmed -match '^(?:from\s+([a-zA-Z0-9_\.]+)\s+import|import\s+([a-zA-Z0-9_\.]+))') {
                $importedModule = if ($Matches[1]) { $Matches[1] } else { $Matches[2] }
                $rootPkg = ($importedModule.Split('.')[0]).ToLower()

                # Kiểm tra biên giới kiến trúc: edge/ không được import từ cloud/ hoặc dashboard/
                if ($relPathNormalized -match '^edge/' -and ($rootPkg -in @("cloud", "dashboard"))) {
                    Add-Violation `
                        -Rule "ARCH-BOUNDARY-PYTHON" `
                        -File $relPath `
                        -Line $lineNum `
                        -Cause "Vi phạm kiến trúc phân tầng: Module tầng 'edge/' đang import trực tiếp từ '$rootPkg/'." `
                        -Action "Di chuyển logic dùng chung sang thư mục 'common/' hoặc 'config.py'; tuyệt đối không để 'edge/' phụ thuộc vào '$rootPkg/'."
                }
                if ($relPathNormalized -match '^core/' -and ($rootPkg -in @("ui", "dashboard", "api"))) {
                    Add-Violation `
                        -Rule "ARCH-BOUNDARY-PYTHON" `
                        -File $relPath `
                        -Line $lineNum `
                        -Cause "Vi phạm kiến trúc: Tầng lõi 'core/' không được phụ thuộc ngược vào tầng giao diện/API '$rootPkg/'." `
                        -Action "Đảo ngược chiều phụ thuộc (Dependency Inversion) hoặc tách interface sang module chung."
                }

                # Kiểm tra Local-Prod Dependency Parity nếu dự án có requirements.txt
                if ((Test-Path $reqFile) -and (-not [string]::IsNullOrWhiteSpace($rootPkg))) {
                    $isStd = $pythonStdLib -contains $rootPkg
                    $isLocal = ($localModuleNames -contains $rootPkg) -or ($localDirNames -contains $rootPkg)
                    $isDeclared = $declaredPyPackages -contains $rootPkg
                    if (-not ($isStd -or $isLocal -or $isDeclared)) {
                        Add-Violation `
                            -Rule "LOCAL-PROD-MISSING-DEP" `
                            -File $relPath `
                            -Line $lineNum `
                            -Cause "Thư viện '$rootPkg' được import nhưng chưa khai báo trong requirements.txt (chạy được ở máy local nhưng sẽ crash ở Production)." `
                            -Action "Thêm package tương ứng của '$rootPkg' kèm phiên bản vào file requirements.txt."
                    }
                }
            }

            # Đo kích thước và độ phức tạp hàm Python
            if ($line -match '^(\s*)def\s+([a-zA-Z0-9_]+)\s*\(') {
                $currentIndent = $Matches[1].Length
                if ($inFunc -and ($currentIndent -le $funcIndent)) {
                    $funcLen = $lineNum - $funcStartLine
                    if ($funcLen -gt $MaxFunctionLines) {
                        Add-Violation -Rule "ANTI-DEBT-FUNC-SIZE" -File $relPath -Line $funcStartLine `
                            -Cause "Hàm '$funcName' dài $funcLen dòng (vượt giới hạn $MaxFunctionLines dòng)." `
                            -Action "Tách hàm '$funcName' thành các hàm con nhỏ hơn."
                    }
                    if ($funcComplexity -gt $MaxComplexity) {
                        Add-Violation -Rule "ANTI-DEBT-COMPLEXITY" -File $relPath -Line $funcStartLine `
                            -Cause "Hàm '$funcName' có độ phức tạp nhánh = $funcComplexity (vượt giới hạn $MaxComplexity)." `
                            -Action "Đơn giản hóa các nhánh if/elif/for/while hoặc áp dụng Guard Clauses / Strategy Pattern."
                    }
                }
                $inFunc = $true
                $funcIndent = $currentIndent
                $funcName = $Matches[2]
                $funcStartLine = $lineNum
                $funcComplexity = 1
            } elseif ($inFunc) {
                if (-not [string]::IsNullOrWhiteSpace($trimmed) -and $trimmed -notmatch '^#') {
                    $leadingSpaces = ($line -replace '^(\s*).*$', '$1').Length
                    if ($leadingSpaces -le $funcIndent -and $lineNum -gt $funcStartLine) {
                        $funcLen = $lineNum - $funcStartLine
                        if ($funcLen -gt $MaxFunctionLines) {
                            Add-Violation -Rule "ANTI-DEBT-FUNC-SIZE" -File $relPath -Line $funcStartLine `
                                -Cause "Hàm '$funcName' dài $funcLen dòng (vượt giới hạn $MaxFunctionLines dòng)." `
                                -Action "Tách hàm '$funcName' thành các hàm con nhỏ hơn."
                        }
                        if ($funcComplexity -gt $MaxComplexity) {
                            Add-Violation -Rule "ANTI-DEBT-COMPLEXITY" -File $relPath -Line $funcStartLine `
                                -Cause "Hàm '$funcName' có độ phức tạp nhánh = $funcComplexity (vượt giới hạn $MaxComplexity)." `
                                -Action "Đơn giản hóa các nhánh điều kiện trong hàm '$funcName'."
                        }
                        $inFunc = $false
                    } else {
                        if ($trimmed -match '^(if|elif|for|while|except)\b|\band\b|\bor\b') {
                            $funcComplexity++
                        }
                    }
                }
            }
        }

        # Kiểm tra cho JS/TS và C++
        if ($ext -in @(".js", ".ts", ".jsx", ".tsx", ".mjs")) {
            if ($relPathNormalized -match '^core/' -and ($line -match '\b(document|window)\.' -or $line -match 'from\s+[''"](?:\.\./)*ui/')) {
                Add-Violation `
                    -Rule "ARCH-BOUNDARY-WEB-JS" `
                    -File $relPath `
                    -Line $lineNum `
                    -Cause "Vi phạm kiến trúc Web JS: Tầng logic lõi 'core/' đang truy cập trực tiếp DOM (document/window) hoặc import từ 'ui/'." `
                    -Action "Giữ 'core/' thuần túy xử lý dữ liệu/thuật toán và truyền kết quả ra 'ui/' qua hàm callback hoặc state."
            }
        }

        if ($ext -in @(".cpp", ".cc", ".c", ".hpp", ".h")) {
            if ($relPathNormalized -match '^core/' -and $trimmed -match '^#include\s+[<"](?:hal|platform)/') {
                Add-Violation `
                    -Rule "ARCH-BOUNDARY-CPP" `
                    -File $relPath `
                    -Line $lineNum `
                    -Cause "Vi phạm kiến trúc C++: Tầng thuật toán lõi 'core/' đang #include trực tiếp thư viện phần cứng 'hal/' hoặc 'platform/'." `
                    -Action "Giao tiếp với phần cứng thông qua lớp trừu tượng (interface/header trong 'include/')."
            }
        }

        # Đo kích thước và độ phức tạp hàm cho JS/TS và C++
        if ($ext -in @(".js", ".ts", ".jsx", ".tsx", ".mjs", ".cpp", ".cc", ".c")) {
            if (-not $inFunc -and $trimmed -match '^(?:export\s+)?(?:async\s+)?function\s+([a-zA-Z0-9_]+)\s*\(|^(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>|^(?:[a-zA-Z0-9_:<>\*&\s]+)\s+([a-zA-Z0-9_]+)\s*\([^;]*\)\s*\{$') {
                $inFunc = $true
                $funcName = if ($Matches[1]) { $Matches[1] } elseif ($Matches[2]) { $Matches[2] } else { $Matches[3] }
                $funcStartLine = $lineNum
                $funcComplexity = 1
                $braceDepth = ($line.ToCharArray() | Where-Object { $_ -eq '{' }).Count - ($line.ToCharArray() | Where-Object { $_ -eq '}' }).Count
                if ($braceDepth -le 0) { $inFunc = $false }
            } elseif ($inFunc) {
                $braceDepth += ($line.ToCharArray() | Where-Object { $_ -eq '{' }).Count - ($line.ToCharArray() | Where-Object { $_ -eq '}' }).Count
                if ($trimmed -match '\b(if|else\s+if|for|while|case|catch)\b|\&\&|\|\|') {
                    $funcComplexity++
                }
                if ($braceDepth -le 0) {
                    $funcLen = $lineNum - $funcStartLine + 1
                    if ($funcLen -gt $MaxFunctionLines) {
                        Add-Violation -Rule "ANTI-DEBT-FUNC-SIZE" -File $relPath -Line $funcStartLine `
                            -Cause "Hàm '$funcName' dài $funcLen dòng (vượt giới hạn $MaxFunctionLines dòng)." `
                            -Action "Tách hàm '$funcName' thành các hàm nhỏ hơn."
                    }
                    if ($funcComplexity -gt $MaxComplexity) {
                        Add-Violation -Rule "ANTI-DEBT-COMPLEXITY" -File $relPath -Line $funcStartLine `
                            -Cause "Hàm '$funcName' có độ phức tạp nhánh = $funcComplexity (vượt giới hạn $MaxComplexity)." `
                            -Action "Giảm số lượng nhánh điều kiện lồng nhau trong hàm '$funcName'."
                    }
                    $inFunc = $false
                }
            }
        }
    }

    # Kết thúc file Python mà vẫn đang trong hàm cuối cùng
    if ($ext -eq ".py" -and $inFunc) {
        $funcLen = $lines.Count - $funcStartLine + 1
        if ($funcLen -gt $MaxFunctionLines) {
            Add-Violation -Rule "ANTI-DEBT-FUNC-SIZE" -File $relPath -Line $funcStartLine `
                -Cause "Hàm '$funcName' dài $funcLen dòng (vượt giới hạn $MaxFunctionLines dòng)." `
                -Action "Tách hàm '$funcName' thành các hàm con nhỏ hơn."
        }
        if ($funcComplexity -gt $MaxComplexity) {
            Add-Violation -Rule "ANTI-DEBT-COMPLEXITY" -File $relPath -Line $funcStartLine `
                -Cause "Hàm '$funcName' có độ phức tạp nhánh = $funcComplexity (vượt giới hạn $MaxComplexity)." `
                -Action "Đơn giản hóa các nhánh điều kiện trong hàm '$funcName'."
        }
    }
}

# Chạy Automated Tests nếu có và không bật cờ SkipTests
if (-not $SkipTests) {
    $testsDir = Join-Path $resolvedPath "tests"
    if ($Profile -eq "python-iot-ai" -and (Test-Path $testsDir)) {
        $pyFilesInTests = @(Get-ChildItem -Path $testsDir -Filter "test_*.py" -Recurse -ErrorAction SilentlyContinue)
        if ($pyFilesInTests.Count -gt 0) {
            Write-Host "-> Đang chạy kiểm thử tự động Python (pytest/unittest)..." -ForegroundColor DarkCyan
            & python -m unittest discover -s $testsDir -p "test_*.py"
            if ($LASTEXITCODE -ne 0) {
                Add-Violation -Rule "AUTOMATED-TEST-FAILURE" -File "tests/" -Line 1 `
                    -Cause "Bộ kiểm thử tự động Python thất bại." `
                    -Action "Kiểm tra log lỗi bên trên và sửa logic code cho đến khi toàn bộ test đều PASS."
            }
        }
    }
}

if ($violations.Count -gt 0) {
    Write-Host "`n[FAILED] Phát hiện $($violations.Count) vi phạm trong quá trình kiểm định:" -ForegroundColor Red
    foreach ($v in $violations) {
        Write-Host "--------------------------------------------------------" -ForegroundColor DarkGray
        Write-Host "[VI PHẠM] [$($v.Rule)] tại $($v.File):$($v.Line)" -ForegroundColor Red
        Write-Host "[NGUYÊN NHÂN] $($v.Cause)" -ForegroundColor Yellow
        Write-Host "[HÀNH ĐỘNG BẮT BUỘC] $($v.Action)" -ForegroundColor Cyan
    }
    exit 1
}

Write-Host "[PASS] Toàn bộ kiểm định Kiến trúc, Anti-Code-Debt và Local-Prod Parity đều đạt chuẩn!" -ForegroundColor Green
exit 0

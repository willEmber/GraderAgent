param([string]$Compiler = 'gcc')
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
Push-Location -LiteralPath $taskRoot
try {
    foreach ($taskDir in @('build','models','results')) { New-Item -ItemType Directory -Path $taskDir -Force | Out-Null }
    & $Compiler -std=c11 -O2 -Wall -Wextra -Werror -pedantic recognizer.c -lm -o build/recognizer.exe
    if ($LASTEXITCODE -ne 0) { throw '主程序编译失败' }
    & $Compiler -std=c11 -O2 -Wall -Wextra -Werror -pedantic tests/test_recognizer.c -lm -o build/test_recognizer.exe
    if ($LASTEXITCODE -ne 0) { throw '模块测试编译失败' }
    & ./build/test_recognizer.exe
    if ($LASTEXITCODE -ne 0) { throw '模块测试失败' }
    foreach ($taskCase in @('A','B')) {
        foreach ($taskSuffix in @('','_fixed')) {
            $taskName = "bug_case_${taskCase}${taskSuffix}"
            & $Compiler -std=c11 -O2 -Wall -Wextra -Werror -pedantic "examples/$taskName.c" -lm -o "build/$taskName.exe"
            if ($LASTEXITCODE -ne 0) { throw "案例编译失败: $taskName" }
            & "./build/$taskName.exe"
            if ($LASTEXITCODE -ne 0) { throw "案例运行失败: $taskName" }
        }
    }
    Write-Output '全部模块测试和两组错误诊断案例执行完成。'
} finally { Pop-Location }

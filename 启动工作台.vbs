' Launch local video workbench (hidden service + open browser)
Set ws = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

root = fso.GetParentFolderName(WScript.ScriptFullName)
py = root & "\.venv\Scripts\pythonw.exe"
pyf = root & "\.venv\Scripts\python.exe"
script = root & "\workbench.py"
url = "http://127.0.0.1:8765/"
statusUrl = "http://127.0.0.1:8765/api/status"

' 探测服务是否真的就绪（/api/status 返回 200 才算，而不是任意程序占了端口）
Function IsReady()
    Dim h
    Set h = CreateObject("MSXML2.XMLHTTP")
    On Error Resume Next
    h.Open "GET", statusUrl, True
    h.Send
    ' 最多等 2 秒，避免上个实例死锁时永久挂住
    deadline = DateAdd("s", 2, Now)
    Do While h.ReadyState <> 4 And Now < deadline
        WScript.Sleep 50
    Loop
    IsReady = (h.Status = 200)
    On Error GoTo 0
End Function

If Not IsReady() Then
    If fso.FileExists(py) Then
        ws.Run """" & py & """ """ & script & """", 0, False
    ElseIf fso.FileExists(pyf) Then
        ws.Run """" & pyf & """ """ & script & """", 0, False
    Else
        MsgBox "没找到 Python 环境（.venv\Scripts\python.exe）。" & vbCrLf & "请先运行「一键安装.bat」。", 16, "启动失败"
        WScript.Quit 1
    End If
    ' 轮询端口直到可用（最多 15 秒），慢机也能等到；不再固定 Sleep 1500 就开浏览器
    ready = False
    deadline = DateAdd("s", 15, Now)
    Do While Now < deadline
        If IsReady() Then
            ready = True
            Exit Do
        End If
        WScript.Sleep 300
    Loop
    If Not ready Then
        MsgBox "工作台启动超时。" & vbCrLf & "可能端口 8765 被别的程序占用，或 Python 环境有问题。" & vbCrLf & "可手动运行 .venv\Scripts\python.exe workbench.py 看报错。", 16, "启动失败"
        WScript.Quit 1
    End If
End If

ws.Run url, 1, False

' Launch local video workbench (hidden service + open browser)
Set ws = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

root = fso.GetParentFolderName(WScript.ScriptFullName)
py = root & "\.venv\Scripts\pythonw.exe"
script = root & "\workbench.py"
url = "http://127.0.0.1:8765/"

Set http = CreateObject("MSXML2.XMLHTTP")
On Error Resume Next
http.Open "GET", url, False
http.Send
running = (http.Status = 200)
On Error GoTo 0

If Not running Then
    If fso.FileExists(py) Then
        ws.Run """" & py & """ """ & script & """", 0, False
    Else
        ws.Run """" & root & "\.venv\Scripts\python.exe"" """ & script & """", 0, False
    End If
    WScript.Sleep 1500
End If

ws.Run url, 1, False

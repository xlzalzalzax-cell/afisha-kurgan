' Запускает команду без окна консоли (для задач Планировщика).
' Использование: wscript.exe //nologo run-hidden.vbs "D:\path\script.cmd"

Set shell = CreateObject("WScript.Shell")
If WScript.Arguments.Count = 0 Then
  WScript.Quit 1
End If

command = """" & WScript.Arguments(0) & """"
If WScript.Arguments.Count > 1 Then
  For i = 1 To WScript.Arguments.Count - 1
    command = command & " " & WScript.Arguments(i)
  Next
End If

' 0 = скрытое окно, False = не ждать завершения
shell.Run command, 0, False

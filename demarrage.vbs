' Demarre ClipMaker en arriere-plan, sans fenetre (raccourci place dans le dossier Demarrage de Windows).
' Attend 20 s que Windows et le reseau soient prets.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dossier = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dossier
WScript.Sleep 20000
sh.Run "cmd /c """ & dossier & "\start_silencieux.bat""", 0, False

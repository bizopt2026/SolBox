' ============================================================================
' sap_download.vbs - download the SAP sales opportunity list (T-code ZPSE0001)
' as XLSX into the SolBox dept-opportunity inbox folder.
'
' Called by scripts\sap_sync.ps1 (weekly Windows task). Manual run:
'   cscript //nologo scripts\sap_download.vbs <config.ini> <inbox folder>
'
' Config (KEY=VALUE, '#' comments, UTF-16 LE like the sales-pipeline's
' tools\sap-config.ini, which can be reused as is; NOT in git - it holds the
' SAP password): CONN, USERID, PASSWD, LANGU. See sap-config.sample.ini.
' PASSWD should stay empty: sap_sync.ps1 passes the account saved in Windows
' Credential Manager through standard input when the third argument is "stdin"
' (one line, "SAP:<user>|<password>", each character as 4 hex digits; empty line
' = nothing saved). It wins over the config. Never on the command line or in logs.
' With no saved account, a logged-in SAP GUI session must already be open.
'
' Output: <inbox>\ZPSE0001_<yyyymmdd>_<hhmmss>.xlsx. Written as a dot-prefixed
' name first and renamed when complete, so the SolBox server never picks up a
' half-written file. Prints "OK|<path>|<rows>" or "FAIL|<message>".
' Log: <inbox>\sap-download.log
'
' Ported from the sales-pipeline app's tools\sap-download.vbs (2026-12-10).
' ASCII-only: cscript reads files without a BOM as ANSI.
' Prereq: SAP GUI installed with scripting enabled. Reuses a running SAP
' session if one exists; otherwise starts saplogon and logs in from config.
' ============================================================================
Option Explicit

Dim fso : Set fso = CreateObject("Scripting.FileSystemObject")
Dim CONN, USERID, PASSWD, LANGU, OUTDIR, INI
Dim logFile, session
Dim GRID : GRID = "wnd[0]/usr/cntlCUSTOMER/shellcont/shell"
Dim SAPLOGON : SAPLOGON = "C:\Program Files (x86)\SAP\FrontEnd\SAPgui\saplogon.exe"

If WScript.Arguments.Count < 2 Then
    WScript.Echo "FAIL|usage: cscript //nologo sap_download.vbs <config.ini> <inbox folder>"
    WScript.Quit 1
End If
INI = WScript.Arguments(0)
OUTDIR = WScript.Arguments(1)
ReadConfig
If WScript.Arguments.Count > 2 Then
    If WScript.Arguments(2) = "stdin" Then ReadSavedAccount
End If
If CONN = "" Or (USERID = "" And PASSWD <> "") Then
    WScript.Echo "FAIL|config incomplete (CONN required; save the file as UTF-16 LE, Notepad: 'UTF-16 LE')"
    WScript.Quit 1
End If
If Not fso.FolderExists(OUTDIR) Then fso.CreateFolder OUTDIR
Set logFile = fso.OpenTextFile(fso.BuildPath(OUTDIR, "sap-download.log"), 8, True, -1) ' append, unicode

Main

' ==================== main ====================
Sub Main()
    Dim app, connection
    Log "=== run start ==="
    Set app = GetEngine()
    If app Is Nothing Then Fail "SAP scripting engine not available (SAP GUI not installed or scripting disabled)."

    On Error Resume Next
    If app.Children.Count > 0 Then
        Set connection = app.Children(0)
    Else
        Err.Clear
        Set connection = app.OpenConnection(CONN, True)
        If Err.Number <> 0 Then Fail "OpenConnection failed (check CONN in config): " & Err.Description
    End If
    Set session = Nothing
    Dim sTry
    For sTry = 1 To 30
        Err.Clear
        Set session = connection.Children(0)
        If Err.Number = 0 Then Exit For
        Set session = Nothing
        WScript.Sleep 1000
    Next
    On Error Goto 0
    If session Is Nothing Then Fail "no SAP session available after connect (30s)."

    DoLogin
    ClearPopups
    WaitIdle

    C("wnd[0]/tbar[0]/okcd").Text = "/nzpse0001"
    C("wnd[0]").sendVKey 0
    WScript.Sleep 1200
    WaitIdle
    If session.Info.Transaction <> "ZPSE0001" Then Fail "ZPSE0001 entry failed (now=" & session.Info.Transaction & ")"
    Log "ZPSE0001 OK (default selection = current period)"

    ' execute (F8)
    If Not (C("wnd[0]/tbar[1]/btn[8]") Is Nothing) Then
        C("wnd[0]/tbar[1]/btn[8]").press
    Else
        C("wnd[0]").sendVKey 8
    End If
    WScript.Sleep 2000
    WaitIdle

    Dim g : Set g = C(GRID)
    If g Is Nothing Then Fail "result grid not found."
    Dim rows : rows = g.RowCount
    Log "query rows: " & rows
    If rows = 0 Then Fail "query returned 0 rows."

    ' export: Excel (Office 2007 XLSX)
    g.setCurrentCell -1, ""
    g.contextMenu
    g.selectContextMenuItem "&XXL"
    WScript.Sleep 1500
    WaitIdle
    If C("wnd[1]/usr/cmbG_LISTBOX") Is Nothing Then Fail "export format dialog did not appear."
    C("wnd[1]/usr/radRB_OTHERS").select
    C("wnd[1]/usr/cmbG_LISTBOX").key = "10"      ' 10 = Excel (Office 2007 XLSX)
    C("wnd[1]/tbar[0]/btn[0]").press
    WScript.Sleep 1500
    WaitIdle

    ' save dialog: keep SAP default dir, set our filename
    If C("wnd[1]/usr/ctxtDY_FILENAME") Is Nothing Then Fail "save dialog did not appear."
    Dim saveDir : saveDir = C("wnd[1]/usr/ctxtDY_PATH").Text
    If Right(saveDir, 1) <> "\" Then saveDir = saveDir & "\"
    Dim fname : fname = OutName()
    C("wnd[1]/usr/ctxtDY_FILENAME").Text = fname
    C("wnd[1]/tbar[0]/btn[11]").press            ' replace (overwrite if exists)
    WScript.Sleep 2000
    WaitIdle

    ' trailing popups: overwrite confirm (btn[11]) or info/OK (Enter).
    ' Success is judged by the saved file existing, not by popup titles.
    Dim pp
    For pp = 1 To 6
        If C("wnd[1]") Is Nothing Then Exit For
        If Not (C("wnd[1]/tbar[0]/btn[11]") Is Nothing) Then
            C("wnd[1]/tbar[0]/btn[11]").press
        Else
            C("wnd[1]").sendVKey 0
        End If
        WScript.Sleep 1000
        WaitIdle
    Next

    Dim srcPath : srcPath = saveDir & fname
    Dim n
    For n = 1 To 20
        If fso.FileExists(srcPath) Then Exit For
        WScript.Sleep 300
    Next
    If Not fso.FileExists(srcPath) Then Fail "saved file not found: " & srcPath

    ' copy under a dot name, then rename: the server skips dot-prefixed files
    Dim tmpPath : tmpPath = fso.BuildPath(OUTDIR, "." & fname)
    Dim destPath : destPath = fso.BuildPath(OUTDIR, fname)
    If fso.FileExists(tmpPath) Then fso.DeleteFile tmpPath
    If fso.FileExists(destPath) Then fso.DeleteFile destPath
    fso.CopyFile srcPath, tmpPath, True
    fso.MoveFile tmpPath, destPath

    ' best-effort cleanup of the SAP-side copy
    Dim d
    On Error Resume Next
    For d = 1 To 6
        Err.Clear
        fso.DeleteFile srcPath
        If Err.Number = 0 Then Exit For
        WScript.Sleep 500
    Next
    On Error Goto 0

    Log "download done: " & destPath & " (" & fso.GetFile(destPath).Size & " bytes, " & rows & " rows)"
    WScript.Echo "OK|" & destPath & "|" & rows
    logFile.Close
End Sub

' ==================== helpers ====================
Sub ReadConfig()
    If Not fso.FileExists(INI) Then
        WScript.Echo "FAIL|config not found: " & INI & " (copy scripts\sap-config.sample.ini and fill in)"
        WScript.Quit 1
    End If
    Dim f : Set f = fso.OpenTextFile(INI, 1, False, -1) ' read, unicode (UTF-16 LE)
    Do While Not f.AtEndOfStream
        Dim line : line = Trim(f.ReadLine)
        If Len(line) > 0 And Left(line, 1) <> "#" And InStr(line, "=") > 0 Then
            Dim k : k = UCase(Trim(Left(line, InStr(line, "=") - 1)))
            Dim v : v = Trim(Mid(line, InStr(line, "=") + 1))
            Select Case k
                Case "CONN"   : CONN = v
                Case "USERID" : USERID = v
                Case "PASSWD" : PASSWD = v
                Case "LANGU"  : LANGU = v
            End Select
        End If
    Loop
    f.Close
    If LANGU = "" Then LANGU = "KO"
End Sub

' --- saved account from standard input (tests\windows\scripts_smoke.ps1 runs this block on its own) ---
Sub ReadSavedAccount()
    Dim line, cut
    If WScript.StdIn.AtEndOfStream Then Exit Sub
    line = Trim(WScript.StdIn.ReadLine)
    cut = InStr(line, "SAP:")   ' skip a byte-order mark that .NET may write first (UTF-8 console)
    If cut = 0 Then Exit Sub
    line = Mid(line, cut + 4)
    cut = InStr(line, "|")
    If cut < 2 Or cut = Len(line) Then Exit Sub
    USERID = FromHex(Left(line, cut - 1))
    PASSWD = FromHex(Mid(line, cut + 1))
End Sub

Function FromHex(h)
    Dim n, out
    out = ""
    For n = 1 To Len(h) - 3 Step 4
        out = out & ChrW(CLng("&H" & Mid(h, n, 4)))
    Next
    FromHex = out
End Function
' --- end of saved account ---

Function Pad2(x)
    Pad2 = Right("0" & x, 2)
End Function

Function OutName()
    Dim t : t = Now
    OutName = "ZPSE0001_" & Year(t) & Pad2(Month(t)) & Pad2(Day(t)) & "_" & _
        Pad2(Hour(t)) & Pad2(Minute(t)) & Pad2(Second(t)) & ".xlsx"
End Function

Function GetEngine()
    Dim SapGuiAuto, app, sh, t
    Set GetEngine = Nothing
    On Error Resume Next
    For t = 1 To 45
        Err.Clear
        Set SapGuiAuto = GetObject("SAPGUI")
        If Err.Number = 0 Then
            Set app = SapGuiAuto.GetScriptingEngine
            If Err.Number = 0 Then
                Set GetEngine = app
                Exit Function
            End If
        End If
        If t = 1 Then
            Set sh = CreateObject("WScript.Shell")
            sh.Run """" & SAPLOGON & """", 1, False
        End If
        WScript.Sleep 1000
    Next
    On Error Goto 0
End Function

Function C(id)
    Set C = session.findById(id, False)
End Function

Sub DoLogin()
    If C("wnd[0]/usr/txtRSYST-BNAME") Is Nothing Then Exit Sub
    If PASSWD = "" Then Fail "SAP login screen is open but no SAP account is saved for this Windows account (SolBox admin > system, or scripts\sap_account.ps1 -Save)."
    C("wnd[0]/usr/txtRSYST-BNAME").Text = USERID
    C("wnd[0]/usr/pwdRSYST-BCODE").Text = PASSWD
    PASSWD = ""
    If Not (C("wnd[0]/usr/txtRSYST-LANGU") Is Nothing) Then C("wnd[0]/usr/txtRSYST-LANGU").Text = LANGU
    C("wnd[0]").sendVKey 0
    WScript.Sleep 1500
    HandleMultiLogon
    Dim sb : Set sb = C("wnd[0]/sbar")
    If Not (sb Is Nothing) Then
        If sb.MessageType = "E" Then Fail "login failed: " & sb.Text
    End If
End Sub

' Multiple-logon dialog (same user logged on elsewhere): option 2 = continue
' without ending the other sessions.
Sub HandleMultiLogon()
    If C("wnd[1]/usr/radMULTI_LOGON_OPT2") Is Nothing Then Exit Sub
    C("wnd[1]/usr/radMULTI_LOGON_OPT2").select
    If Not (C("wnd[1]/tbar[0]/btn[0]") Is Nothing) Then
        C("wnd[1]/tbar[0]/btn[0]").press
    Else
        C("wnd[1]").sendVKey 0
    End If
    Log "multi-logon popup: kept other sessions, continuing this logon"
    WScript.Sleep 1500
End Sub

Sub ClearPopups()
    Dim k, w
    For k = 1 To 6
        HandleMultiLogon
        Set w = C("wnd[2]")
        If w Is Nothing Then Set w = C("wnd[1]")
        If w Is Nothing Then Exit Sub
        w.sendVKey 0
        WScript.Sleep 600
    Next
End Sub

Sub WaitIdle()
    Dim n
    For n = 1 To 80
        If session.Busy = False Then Exit Sub
        WScript.Sleep 250
    Next
End Sub

Sub Log(msg)
    logFile.WriteLine "[" & Now & "] " & msg
End Sub

Sub Fail(msg)
    If Not IsEmpty(logFile) Then
        Log "ERROR: " & msg
        logFile.Close
    End If
    WScript.Echo "FAIL|" & msg
    WScript.Quit 1
End Sub

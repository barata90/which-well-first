' =====================================================================
' Build the WIMS front-end tables in the current Access database.
' Usage: create an empty .accdb, open the VBA editor (Alt+F11), insert a
' module, paste this code, set SCRIPT_PATH and run BuildWimsTables.
' Statements run through ADO (CurrentProject.Connection), which accepts
' ANSI-92 SQL, so the CHECK constraints in the script are created too.
' =====================================================================
Option Compare Database
Option Explicit

Private Const SCRIPT_PATH As String = "C:\wims\sql\msaccess\01_schema_jet.sql"

Public Sub BuildWimsTables()
    Dim sqlText As String, statements() As String, stmt As Variant
    Dim cleaned As String, ok As Long, failed As Long

    sqlText = ReadTextFile(SCRIPT_PATH)
    statements = Split(StripComments(sqlText), ";")

    For Each stmt In statements
        cleaned = Trim$(Replace(Replace(stmt, vbCr, " "), vbLf, " "))
        If Len(cleaned) > 0 Then
            On Error Resume Next
            CurrentProject.Connection.Execute cleaned
            If Err.Number <> 0 Then
                failed = failed + 1
                Debug.Print "FAILED: "; Left$(cleaned, 80); " -> "; Err.Description
                Err.Clear
            Else
                ok = ok + 1
            End If
            On Error GoTo 0
        End If
    Next stmt
    MsgBox ok & " statements executed, " & failed & " failed (see the Immediate window).", vbInformation, "WIMS"
End Sub

Private Function ReadTextFile(ByVal path As String) As String
    Dim f As Integer
    f = FreeFile
    Open path For Input As #f
    ReadTextFile = Input$(LOF(f), f)
    Close #f
End Function

Private Function StripComments(ByVal text As String) As String
    Dim lines() As String, i As Long, out As String, p As Long
    lines = Split(Replace(text, vbCrLf, vbLf), vbLf)
    For i = LBound(lines) To UBound(lines)
        p = InStr(lines(i), "--")
        If p > 0 Then lines(i) = Left$(lines(i), p - 1)
        out = out & lines(i) & vbLf
    Next i
    StripComments = out
End Function

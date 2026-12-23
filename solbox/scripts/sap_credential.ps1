# SAP 계정을 Windows 자격 증명 관리자에서 읽고 쓰는 함수 (2026-12-23). sap_sync.ps1 과 sap_account.ps1 이 ". .\sap_credential.ps1" 로 불러 쓴다.
# 비밀번호는 C# 안에서만 다룬다: PowerShell 변수·파이프·명령줄·로그에 놓이지 않게 (모듈 로깅이 켜져 있어도 값이 남지 않게).
# 웹 화면(관리 > 시스템 "SAP 계정", app\sap_account.py)이 저장한 값과 같은 자리를 쓴다. 이 Windows 계정만 읽을 수 있다.
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
$ErrorActionPreference = "Stop"
$SapCredTarget = "SolBox/sap"   # app\sap_account.py 의 TARGET 과 같다

if (-not ("SolBox.SapCred" -as [type])) {
    $sapCredSource = @'
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Text;

namespace SolBox {
    public static class SapCred {
        const int GENERIC = 1, LOCAL_MACHINE = 2, NOT_FOUND = 1168, MAX_BLOB = 2560;

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct CREDENTIAL {
            public int Flags; public int Type; public string TargetName; public string Comment;
            public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
            public int CredentialBlobSize; public IntPtr CredentialBlob; public int Persist;
            public int AttributeCount; public IntPtr Attributes; public string TargetAlias; public string UserName;
        }

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool CredReadW(string target, int type, int flags, out IntPtr cred);
        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool CredWriteW(ref CREDENTIAL cred, int flags);
        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool CredDeleteW(string target, int type, int flags);
        [DllImport("advapi32.dll")]
        static extern void CredFree(IntPtr cred);

        static bool Open(string target, out IntPtr p) {
            if (CredReadW(target, GENERIC, 0, out p)) return true;
            int code = Marshal.GetLastWin32Error();
            if (code == NOT_FOUND) return false;
            throw new Win32Exception(code);
        }

        // 바꾼 때 (저장된 것이 없으면 null). 비밀번호는 돌려주지 않는다.
        public static DateTime? WrittenAt(string target) {
            IntPtr p;
            if (!Open(target, out p)) return null;
            try {
                CREDENTIAL c = (CREDENTIAL)Marshal.PtrToStructure(p, typeof(CREDENTIAL));
                long ticks = ((long)c.LastWritten.dwHighDateTime << 32) | (uint)c.LastWritten.dwLowDateTime;
                return DateTime.FromFileTime(ticks);
            } finally { CredFree(p); }
        }

        public static void Save(string target, string user, SecureString password) {
            if (String.IsNullOrEmpty(user) || user.Length > 40 || password == null || password.Length == 0 || password.Length > 40)
                throw new ArgumentException("SAP id and password are required (40 characters or fewer).");
            IntPtr blob = Marshal.SecureStringToGlobalAllocUnicode(password);
            try {
                CREDENTIAL c = new CREDENTIAL();
                c.Type = GENERIC; c.TargetName = target; c.UserName = user; c.Persist = LOCAL_MACHINE;
                c.CredentialBlob = blob; c.CredentialBlobSize = password.Length * 2;
                if (!CredWriteW(ref c, 0)) throw new Win32Exception(Marshal.GetLastWin32Error());
            } finally { Marshal.ZeroFreeGlobalAllocUnicode(blob); }
        }

        public static bool Remove(string target) {
            if (CredDeleteW(target, GENERIC, 0)) return true;
            int code = Marshal.GetLastWin32Error();
            if (code == NOT_FOUND) return false;
            throw new Win32Exception(code);
        }

        static string Hex(string s) {
            StringBuilder b = new StringBuilder();
            foreach (char ch in s) b.Append(((int)ch).ToString("X4"));
            return b.ToString();
        }

        // 비밀번호를 받는 프로그램은 여기서 정한 둘뿐이다 (보안 검토 2026-12-23): Windows 의 cscript.exe 와 이 파일 옆의 sap_download.vbs.
        // 부르는 쪽은 프로그램·스크립트·저장 이름을 고를 수 없다. cmd 를 거치지 않고, PATH 나 현재 폴더에서 찾지 않는다.
        const string SAP_TARGET = "SolBox/sap";
        const string SCRIPT = @"__SAP_DOWNLOAD_VBS__";

        // 경로 인자 하나: 따옴표로 인자를 더 끼워 넣거나 "//" 로 cscript 옵션을 바꾸지 못하게 한다.
        static string PathArg(string path) {
            if (String.IsNullOrEmpty(path) || path.IndexOf('"') >= 0 || path.StartsWith("/") || !Path.IsPathRooted(path))
                throw new ArgumentException("A full path without quotes is required.");
            string full = Path.GetFullPath(path);
            if (full.EndsWith("\\")) full += ".";   // 끝의 \ 가 닫는 따옴표를 먹지 않게
            return "\"" + full + "\"";
        }

        // sap_download.vbs 를 돌리고 표준 입력으로만 "SAP:아이디|비밀번호"(글자마다 16진수 4자리)를 준다. useSaved 가 아니거나 저장된 것이 없으면 빈 줄.
        // 명령줄·환경 변수·임시 파일에는 놓이지 않는다. 표준 출력과 표준 오류(VBS 실행 오류)를 이어 돌려준다 (비밀번호는 들어 있지 않다).
        public static string RunSapDownload(bool useSaved, string configPath, string inboxDir, out int exitCode) {
            string host = Path.Combine(Environment.SystemDirectory, "cscript.exe");
            string arguments = "//nologo " + PathArg(SCRIPT) + " " + PathArg(configPath) + " " + PathArg(inboxDir) + " stdin";
            if (!File.Exists(SCRIPT)) throw new FileNotFoundException("sap_download.vbs is missing next to sap_credential.ps1.");
            string line = "";
            IntPtr p;
            if (useSaved && Open(SAP_TARGET, out p)) {
                try {
                    CREDENTIAL c = (CREDENTIAL)Marshal.PtrToStructure(p, typeof(CREDENTIAL));
                    string pw = c.CredentialBlobSize > 0 ? Marshal.PtrToStringUni(c.CredentialBlob, c.CredentialBlobSize / 2) : "";
                    line = "SAP:" + Hex(c.UserName ?? "") + "|" + Hex(pw);
                } finally { CredFree(p); }
            }
            ProcessStartInfo info = new ProcessStartInfo(host, arguments);
            info.UseShellExecute = false; info.CreateNoWindow = true;
            info.RedirectStandardInput = true; info.RedirectStandardOutput = true; info.RedirectStandardError = true;
            StringBuilder errors = new StringBuilder();
            using (Process proc = new Process()) {
                proc.StartInfo = info;
                proc.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) errors.AppendLine(e.Data); };
                proc.Start();
                proc.BeginErrorReadLine();
                byte[] bytes = Encoding.ASCII.GetBytes(line + "\r\n");
                try {
                    proc.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                    proc.StandardInput.BaseStream.Flush();
                    proc.StandardInput.Close();
                } catch (IOException) { }   // 받는 쪽이 먼저 끝났다: 결과는 출력으로 안다
                string output = proc.StandardOutput.ReadToEnd();
                proc.WaitForExit();
                exitCode = proc.ExitCode;
                return output + "\r\n" + errors.ToString();
            }
        }
    }
}
'@
    Add-Type -TypeDefinition $sapCredSource.Replace("__SAP_DOWNLOAD_VBS__", (Join-Path $PSScriptRoot "sap_download.vbs"))
}

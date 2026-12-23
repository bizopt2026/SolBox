# SAP 계정을 Windows 자격 증명 관리자에서 읽고 쓰는 함수 (2026-12-23). sap_sync.ps1 과 sap_account.ps1 이 ". .\sap_credential.ps1" 로 불러 쓴다.
# 비밀번호는 C# 안에서만 다룬다: PowerShell 변수·파이프·명령줄·로그에 놓이지 않게 (모듈 로깅이 켜져 있어도 값이 남지 않게).
# 웹 화면(관리 > 시스템 "SAP 계정", app\sap_account.py)이 저장한 값과 같은 자리를 쓴다. 이 Windows 계정만 읽을 수 있다.
# 주의: Linux에서 작성되어 실행 검증이 되지 않았습니다. 처음 실행할 때 내용을 확인하세요.
$ErrorActionPreference = "Stop"
$SapCredTarget = "SolBox/sap"   # app\sap_account.py 의 TARGET 과 같다

if (-not ("SolBox.SapCred" -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Diagnostics;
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

        // 명령을 띄우고 표준 입력으로만 "SAP:아이디|비밀번호"(글자마다 16진수 4자리)를 준다. 저장된 것이 없으면 빈 줄.
        // 명령줄·환경 변수·임시 파일에는 놓이지 않는다. 표준 출력을 돌려준다 (비밀번호는 들어 있지 않다).
        public static string Run(string target, string file, string arguments, out int exitCode) {
            string line = "";
            IntPtr p;
            if (!String.IsNullOrEmpty(target) && Open(target, out p)) {
                try {
                    CREDENTIAL c = (CREDENTIAL)Marshal.PtrToStructure(p, typeof(CREDENTIAL));
                    string pw = c.CredentialBlobSize > 0 ? Marshal.PtrToStringUni(c.CredentialBlob, c.CredentialBlobSize / 2) : "";
                    line = "SAP:" + Hex(c.UserName ?? "") + "|" + Hex(pw);
                } finally { CredFree(p); }
            }
            ProcessStartInfo info = new ProcessStartInfo(file, arguments);
            info.UseShellExecute = false; info.CreateNoWindow = true;
            info.RedirectStandardInput = true; info.RedirectStandardOutput = true;
            using (Process proc = Process.Start(info)) {
                byte[] bytes = Encoding.ASCII.GetBytes(line + "\r\n");
                try {
                    proc.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                    proc.StandardInput.BaseStream.Flush();
                    proc.StandardInput.Close();
                } catch (System.IO.IOException) { }   // 받는 쪽이 먼저 끝났다: 결과는 출력으로 안다
                string output = proc.StandardOutput.ReadToEnd();
                proc.WaitForExit();
                exitCode = proc.ExitCode;
                return output;
            }
        }
    }
}
'@
}

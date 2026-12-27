import ctypes, subprocess, sys, time, tempfile, os
from pathlib import Path
R = r'''
import ctypes, subprocess, sys
from ctypes import wintypes
rc = subprocess.call(sys.argv[2:])
k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateFileW.restype = wintypes.HANDLE
h = k.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)
k.ReadConsoleOutputCharacterW.argtypes=[wintypes.HANDLE,wintypes.LPWSTR,wintypes.DWORD,wintypes._COORD,ctypes.POINTER(wintypes.DWORD)]
t = ctypes.create_unicode_buffer(200); n = wintypes.DWORD(); lines=[]
class I(ctypes.Structure): _fields_=[("size",wintypes._COORD),("cur",wintypes._COORD),("a",wintypes.WORD),("w",wintypes.SMALL_RECT),("m",wintypes._COORD)]
i=I(); k.GetConsoleScreenBufferInfo(wintypes.HANDLE(h), ctypes.byref(i))
for y in range(45):
    k.ReadConsoleOutputCharacterW(h,t,min(i.size.X,199),wintypes._COORD(0,y),ctypes.byref(n)); lines.append(t[:n.value].rstrip())
open(sys.argv[1],"w",encoding="utf-8").write(f"exit {rc}\n"+"\n".join(lines))
'''
def check(exe):
    f = Path(tempfile.mkdtemp())/"o.txt"
    pyw = str(Path(sys.base_prefix)/"pythonw.exe")
    for shell in (["powershell","-NoProfile","-Command"],):
        for a in (["--help"],["--version"],["--theme","neon"]):
            subprocess.run([sys.executable,"-c",R,str(f),*shell," ".join([str(exe),*a])+"; Write-Output PROMPT; Start-Sleep 8"],creationflags=subprocess.CREATE_NEW_CONSOLE,timeout=60)
            print("SCRATCH", shell[:1], a, f.read_text(encoding="utf-8").rstrip(), flush=True)
            time.sleep(1)
    r = subprocess.run([str(exe),"--version"],capture_output=True,text=True,timeout=60); print("SCRATCH piped",r)
    u = ctypes.WinDLL("user32"); u.FindWindowW.restype=u.GetDlgItem.restype=ctypes.c_void_p
    u.GetDlgItem.argtypes=[ctypes.c_void_p,ctypes.c_int]; u.SendMessageW.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_size_t,ctypes.c_wchar_p]
    u.PostMessageW.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_void_p,ctypes.c_void_p]
    print("SCRATCH stale box", u.FindWindowW("#32770","PETProjectionDataVisualization"))
    p = subprocess.Popen([pyw,"-c","import subprocess,sys;sys.exit(subprocess.call(sys.argv[1:]))",str(exe),"--theme","neon"])
    box=None
    for _ in range(200):
        time.sleep(.1); box=u.FindWindowW("#32770","PETProjectionDataVisualization")
        if box: break
    t=ctypes.create_unicode_buffer(4000)
    if box: u.SendMessageW(u.GetDlgItem(box,0xFFFF),0x000D,4000,t); u.PostMessageW(box,0x10,None,None)
    print("SCRATCH box",box,repr(t.value),flush=True)
    print("SCRATCH box",box,repr(t.value),p.wait(30) if box else p.poll(),flush=True)

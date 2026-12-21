import asyncio, ctypes, os, socket, sys, threading, tkinter as tk, traceback, webbrowser
from tkinter import messagebox, filedialog
from pathlib import Path
from host import Host
from state import private, legacy, save

def default_ip():
    addrs=socket.gethostbyname_ex(socket.gethostname())[2]
    return next((a for a in addrs if private(a) and not a.startswith('127.')),'127.0.0.1')

def main():
    title='鼠疫 2 · Director Server'
    mutex=ctypes.windll.kernel32.CreateMutexW(None,False,'Local\\VermintwitchServerV2')
    if ctypes.windll.kernel32.GetLastError()==183:
        hwnd=ctypes.windll.user32.FindWindowW(None,title)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd,9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        return
    window=tk.Tk()
    window.title(title)
    window.geometry('580x405')
    window.configure(bg='#171b28')
    loop=asyncio.new_event_loop()
    thread=threading.Thread(target=loop.run_forever,daemon=True)
    thread.start()
    folder=Path(os.environ['LOCALAPPDATA'])/'VermintwitchDirector'/'Server'
    h=Host(folder,default_ip())
    asyncio.run_coroutine_threadsafe(h.start(),loop).result(15)
    def open_ui():
        loop.call_soon_threadsafe(lambda:webbrowser.open(h.make_ticket()))
    def exit_app():
        if messagebox.askokcancel(title,'退出将断开游戏 IRC，重新启动后需要在游戏内重连。'):
            window.destroy()
    def migrate():
        if h.clients or h.db.doc['token']:
            messagebox.showwarning(title,'仅在没有游戏连接且未配对时可以迁移。')
            return
        path=filedialog.askdirectory(title='选择本机 V1 的 certs 目录，仅只读导入')
        if not path:
            return
        try:
            data,pin=legacy(Path(path))
            if not messagebox.askyesno(title,f'确认复用本机 V1 身份？\n{pin}\n将加密保存到 V2 并退出 V2。请重新打开后再配对。'):
                return
            if h.clients or h.db.doc['token']:
                raise ValueError('连接状态已改变')
            save(folder/'identity.json',data)
            window.destroy()
        except Exception as e:
            messagebox.showerror('未迁移',str(e))
    tk.Label(window,text='TWITCH   /   导演台 V2',fg='#c3afff',bg='#171b28',font=('Microsoft YaHei UI',18,'bold')).pack(pady=15)
    status=tk.Label(window,bg='#171b28',fg='white',font=('Microsoft YaHei UI',11),wraplength=510)
    status.pack(pady=8)
    def refresh():
        async def info():
            return h.summary(),h.db.cfg['bind_ip'],h.ocr.language
        s,ip,lang=asyncio.run_coroutine_threadsafe(info(),loop).result(5)
        status.config(text=f'本机管理 127.0.0.1:8766  ·  绑定 {ip}\nOCR {lang}\n'+
                      ('IRC '+', '.join(s['irc']) if s['irc'] else '等待 JOIN · 请在游戏中连接或重新连接 Twitch')+'\n'+s['error'])
        window.after(1500,refresh)
    refresh()
    tk.Button(window,text='打开管理页与配对',command=open_ui,padx=20,pady=6).pack()
    tk.Button(window,text='从本机 V1 导入证书身份（可选）',command=migrate,padx=8,pady=3).pack(pady=10)
    window.protocol('WM_DELETE_WINDOW',exit_app)
    window.after(300,open_ui)
    window.mainloop()
    asyncio.run_coroutine_threadsafe(h.close(),loop).result(15)
    loop.call_soon_threadsafe(loop.stop)

if __name__=='__main__':
    if len(sys.argv) in (2,3) and sys.argv[1]=='--self-test':
        blocked=[]
        def isolated_network(event,args):
            if event in ('socket.connect','socket.getaddrinfo','socket.gethostbyname'):
                host=args[1][0] if event=='socket.connect' else args[0]
                if host not in ('127.0.0.1','::1',None):
                    blocked.append(str(host))
                    raise PermissionError('self-test allows only loopback')
        sys.addaudithook(isolated_network)
        from checks import smoke
        report=Path(sys.argv[2]) if len(sys.argv)==3 else None
        try:
            w=tk.Tk()
            w.withdraw()
            w.update_idletasks()
            w.destroy()
            result=asyncio.run(asyncio.wait_for(smoke(),40))
            if blocked:
                raise RuntimeError('unexpected outbound connection')
            if report:
                report.write_text(result+' loopback-only','utf8')
        except Exception:
            if report:
                report.write_text(traceback.format_exc(),'utf8')
            sys.exit(1)
    elif len(sys.argv)==1:
        try:
            main()
        except Exception as e:
            messagebox.showerror('服务端启动失败',str(e))
            sys.exit(1)
    else:
        sys.exit(2)

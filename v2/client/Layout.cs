using System.Drawing.Imaging;
using System.Diagnostics;
using System.Runtime.InteropServices;

namespace DirectorClient;

internal record Box(double X,double Y,double W,double H)
{
    internal const int MaxPlayers=16;
    internal static bool ValidLayout(Box[]? layout)=>layout is {Length:>=2 and <=MaxPlayers+1} && layout.All(b=>
        b is {X:>=0,Y:>=0,W:>0,H:>0} && b.X+b.W<=1.0000001 && b.Y+b.H<=1.0000001);
    internal static Box[] Defaults()=>[
        new(.30,.65,.40,.20), new(.0395,.1591,.0565,.0124),new(.0395,.3627,.0565,.0124),
        new(.0395,.5662,.0565,.0124),new(.3815,.9751,.2385,.0160)];
    public Rectangle Pixels(Rectangle screen)
    {
        if(!(X>=0&&Y>=0&&W>0&&H>0&&X+W<=1.0000001&&Y+H<=1.0000001))throw new InvalidDataException("布局超出显示器范围");
        return Rectangle.FromLTRB(screen.Left+(int)Math.Round(X*screen.Width),screen.Top+(int)Math.Round(Y*screen.Height),
            screen.Left+(int)Math.Round((X+W)*screen.Width),screen.Top+(int)Math.Round((Y+H)*screen.Height));
    }
    public static Box From(Rectangle r,Rectangle s)=>new((double)(r.Left-s.Left)/s.Width,(double)(r.Top-s.Top)/s.Height,(double)r.Width/s.Width,(double)r.Height/s.Height);
}

internal sealed class Overlay : Form
{
    Rectangle[] boxes;
    Box[] original;
    readonly Stack<(Box[] layout,int index)> undo=new();
    readonly Button addMate,removeMate;
    int selected,drag;
    internal int Selected=>selected;
    internal string Title(int i)=>i==0?"投票区":i==boxes.Length-1?$"P{i} 自身":$"P{i}";
    Point anchor;
    Rectangle initial;
    int Grip=>Math.Max(6,DeviceDpi/14);
    public Box[] Result=>boxes.Select((r,i)=>original[i].Pixels(ClientRectangle)==r?original[i]:Box.From(r,ClientRectangle)).ToArray();
    public Overlay(Rectangle bounds,Box[] layout)
    {
        StartPosition=FormStartPosition.Manual;
        FormBorderStyle=FormBorderStyle.None;
        AutoScaleMode=AutoScaleMode.None;
        ShowInTaskbar=false;
        TopMost=true;
        Opacity=.68;
        BackColor=Color.FromArgb(12,12,25);
        DoubleBuffered=true;
        KeyPreview=true;
        Bounds=bounds;
        if(!Box.ValidLayout(layout))throw new InvalidDataException("布局必须包含投票区和 1–16 根血条");
        original=layout;
        boxes=layout.Select(b=>b.Pixels(ClientRectangle)).ToArray();
        var bar=new FlowLayoutPanel{AutoSize=true,BackColor=Color.FromArgb(40,40,65),Location=new Point(12,12),Padding=new Padding(5)};
        bar.MaximumSize=new Size(Math.Max(1,ClientSize.Width-24),0);
        Button Add(string name,Action a)
        {
            var b=new Button{Text=name,AutoSize=true,TabStop=false,BackColor=Color.White,ForeColor=Color.Black};
            b.Click+=(_,_)=>a();
            bar.Controls.Add(b);
            return b;
        }
        Add("保存 Enter",Accept);
        Add("取消 Esc",()=>DialogResult=DialogResult.Cancel);
        addMate=Add("+ 队友框",AddTeammate);
        removeMate=Add("− 删队友框",RemoveTeammate);
        Add("撤销",Undo);
        Add("还原默认",RestoreDefaults);
        UpdateButtons();
        bar.Controls.Add(new Label{Text="内部拖动 · 边角缩放 · Tab 切换 · 方向键 1px / Shift 10px",ForeColor=Color.White,AutoSize=true,Padding=new Padding(6)});
        Controls.Add(bar);
    }
    void Accept()
    {
        if(boxes.Any(r=>!ClientRectangle.Contains(r)||r.Width<1||r.Height<1)) return;
        DialogResult=DialogResult.OK;
    }
    void Remember()=>undo.Push((Result,selected));
    void UpdateButtons()
    {
        addMate.Enabled=boxes.Length<=Box.MaxPlayers;
        removeMate.Enabled=boxes.Length>2;
    }
    void SetLayout(Box[] layout,int index)
    {
        original=layout;
        boxes=layout.Select(b=>b.Pixels(ClientRectangle)).ToArray();
        selected=index;
        UpdateButtons();
        Invalidate();
    }
    internal void Undo()
    {
        if(undo.TryPop(out var prev))SetLayout(prev.layout,prev.index);
    }
    internal void RestoreDefaults()
    {
        Remember();
        SetLayout(Box.Defaults(),0);
    }
    internal void AddTeammate()
    {
        if(boxes.Length>Box.MaxPlayers)return;
        Remember();
        var layout=Result.ToList();
        Box next=Box.Defaults()[1];
        if(boxes.Length>2)
        {
            var r=boxes[^2];
            int gap=Math.Max(Font.Height+12,r.Height);
            int stride=gap+r.Height;
            if(boxes.Length>3 && boxes[^3].X==r.X)
                stride=Math.Max(stride,r.Top-boxes[^3].Top);
            int y=r.Top+stride;
            if(y+r.Height>ClientSize.Height)
            {
                int x=r.Right+gap;
                if(x+r.Width>ClientSize.Width)x=Math.Max(0,r.Left-r.Width-gap);
                r.X=x;
                y=Math.Min(boxes[1].Top,ClientSize.Height-r.Height);
            }
            r.Y=y;
            next=Box.From(r,ClientRectangle);
        }
        layout.Insert(layout.Count-1,next);
        SetLayout(layout.ToArray(),layout.Count-2);
    }
    internal void RemoveTeammate()
    {
        if(boxes.Length<=2)return;
        Remember();
        int index=selected>0 && selected<boxes.Length-1?selected:boxes.Length-2;
        var layout=Result.ToList();
        layout.RemoveAt(index);
        SetLayout(layout.ToArray(),Math.Min(index,layout.Count-2));
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        for(int i=0;i<boxes.Length;i++)
        {
            var r=boxes[i];
            var color=i==0?Color.Magenta:i==boxes.Length-1?Color.Cyan:Color.Lime;
            using var pen=new Pen(color,i==selected?3:1);
            e.Graphics.DrawRectangle(pen,r);
            using var brush=new SolidBrush(color);
            if(i==selected)
                foreach(int x in new[]{r.Left,r.Left+r.Width/2,r.Right})
                foreach(int y in new[]{r.Top,r.Bottom})
                    e.Graphics.FillRectangle(brush,x-Grip/2,y-Grip/2,Grip,Grip);
            e.Graphics.DrawString($"{Title(i)}  {r.Width} × {r.Height}",Font,brush,r.Left,r.Top>Font.Height+8?r.Top-Font.Height-6:r.Bottom+4);
        }
    }
    (int index,int mode) Hit(Point p)
    {
        foreach(int i in Enumerable.Range(0,boxes.Length).OrderByDescending(i=>i==selected))
        {
            var r=boxes[i];
            if(!Rectangle.Inflate(r,Grip,Grip).Contains(p)) continue;
            int inside=Math.Min(Grip,Math.Max(1,r.Height/4));
            int x=p.X<=r.Left+Grip?1:p.X>=r.Right-Grip?2:0;
            int y=p.Y<=r.Top+inside?4:p.Y>=r.Bottom-inside?8:0;
            return (i,(x|y)==0?16:x|y);
        }
        return (-1,0);
    }
    protected override void OnMouseDown(MouseEventArgs e)
    {
        var (i,m)=Hit(e.Location);
        if(e.Button!=MouseButtons.Left||m==0)return;
        selected=i;drag=m;anchor=e.Location;initial=boxes[i];Remember();Capture=true;Invalidate();
    }
    protected override void OnMouseMove(MouseEventArgs e)
    {
        if(drag==0)
        {
            Cursor=Hit(e.Location).mode switch{16=>Cursors.SizeAll,1 or 2=>Cursors.SizeWE,4 or 8=>Cursors.SizeNS,
                5 or 10=>Cursors.SizeNWSE,6 or 9=>Cursors.SizeNESW,_=>Cursors.Default};
            return;
        }
        boxes[selected]=Adjust(initial,drag,e.X-anchor.X,e.Y-anchor.Y,ClientSize,selected==0);
        Invalidate();
    }
    internal static Rectangle Adjust(Rectangle r,int mode,int dx,int dy,Size size,bool vote)
    {
        if(mode==16)return new(Math.Clamp(r.X+dx,0,size.Width-r.Width),Math.Clamp(r.Y+dy,0,size.Height-r.Height),r.Width,r.Height);
        int w=Math.Min(r.Width,vote?160:24),h=Math.Min(r.Height,vote?60:4);
        return Rectangle.FromLTRB((mode&1)!=0?Math.Clamp(r.Left+dx,0,r.Right-w):r.Left,
            (mode&4)!=0?Math.Clamp(r.Top+dy,0,r.Bottom-h):r.Top,
            (mode&2)!=0?Math.Clamp(r.Right+dx,r.Left+w,size.Width):r.Right,
            (mode&8)!=0?Math.Clamp(r.Bottom+dy,r.Top+h,size.Height):r.Bottom);
    }
    protected override void OnMouseUp(MouseEventArgs e){drag=0;Capture=false;}
    protected override void OnMouseCaptureChanged(EventArgs e)
    {
        if(!Capture&&drag!=0){boxes[selected]=initial;drag=0;Invalidate();}
    }
    protected override bool ProcessCmdKey(ref Message msg,Keys keyData)
    {
        var key=keyData&Keys.KeyCode;
        if(key==Keys.Enter){Accept();return true;}
        if(key==Keys.Escape){DialogResult=DialogResult.Cancel;return true;}
        if(drag!=0)return true;
        if(key==Keys.Tab){selected=(selected+1)%boxes.Length;Invalidate();return true;}
        if(key is Keys.Left or Keys.Right or Keys.Up or Keys.Down)
        {
            Remember();
            int d=keyData.HasFlag(Keys.Shift)?10:1;
            boxes[selected]=Adjust(boxes[selected],16,key==Keys.Left?-d:key==Keys.Right?d:0,
                key==Keys.Up?-d:key==Keys.Down?d:0,ClientSize,selected==0);
            Invalidate();return true;
        }
        return base.ProcessCmdKey(ref msg,keyData);
    }
}

internal record Bar(double ratio,bool down);
internal sealed record Frame(Bar[] Bars,string? Image,double Purple);
internal sealed class Sampler
{
    [DllImport("user32.dll")]static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]static extern uint GetWindowThreadProcessId(IntPtr hwnd,out int pid);
    [DllImport("user32.dll")]static extern bool GetWindowRect(IntPtr hwnd,out RECT rect);
    [StructLayout(LayoutKind.Sequential)]struct RECT {public int L,T,R,B;}
    public static bool GameVisible(Rectangle monitor)
    {
        var h=GetForegroundWindow();
        if(h==0||GetWindowThreadProcessId(h,out int pid)==0||!GetWindowRect(h,out var r))return false;
        using var p=Process.GetProcessById(pid);
        return (p.ProcessName.ToLowerInvariant() is "vermintide2" or "vermintide2_dx12" or "vermintide2_dx11")&&
            r.L<=monitor.Left+2&&r.T<=monitor.Top+2&&r.R>=monitor.Right-2&&r.B>=monitor.Bottom-2;
    }
    int[]? last;
    static Bitmap Grab(Rectangle r)
    {
        var bmp=new Bitmap(r.Width,r.Height,PixelFormat.Format32bppArgb);
        try
        {
            using var g=Graphics.FromImage(bmp);
            g.CopyFromScreen(r.Location,Point.Empty,r.Size,CopyPixelOperation.SourceCopy);
            return bmp;
        }
        catch{bmp.Dispose();throw;}
    }
    internal static Bar Measure(Bitmap bmp)
    {
        int totalCols=Math.Min(80,bmp.Width),aliveCols=0,redCols=0;
        int step=Math.Max(1,bmp.Width/80);
        // Spread the remainder over all samples to cover both ends even at 81–159 px.
        int remainder=bmp.Width-step*totalCols;
        for(int i=0;i<totalCols;i++)
        {
            int x=i*step+(i*remainder+bmp.Width/2)/totalCols;
            int green=0,white=0,red=0;
            for(int y=0;y<bmp.Height;y++)
            {
                var c=bmp.GetPixel(x,y);
                if(c.G>105&&c.G-c.R>25&&c.G-c.B>15)green++;
                if(c.R>185&&c.G>185&&c.B>185)white++;
                if(c.R>150&&c.G<80&&c.B<80)red++;
            }
            double height=bmp.Height;
            if(green/height>=.25||white/height>=.65)aliveCols++;
            if(red/height>=.35)redCols++;
        }
        double ratio=Math.Round((double)aliveCols/totalCols,3);
        return new(ratio,(double)redCols/totalCols>.25||ratio<.05);
    }
    internal (double purple,double diff) Analyze(Bitmap img)
    {
        int n=0, purple=0;
        for(int x=(int)(.44*img.Width);x<(int)(.56*img.Width);x+=2)
        for(int y=(int)(.25*img.Height);y<(int)(.65*img.Height);y+=2)
        {
            var c=img.GetPixel(x,y);
            if(c.B>145&&c.R>70&&c.B-c.G>40&&c.R-c.G>12)purple++;
            n++;
        }
        int[] values=new int[512];
        int sum=0;
        for(int i=0;i<512;i++)
        {
            var c=img.GetPixel((int)((i%32+.5)*img.Width/32),(int)((i/32+.5)*img.Height/16));
            values[i]=(c.R+c.G+c.B)/3;
            if(last!=null)sum+=Math.Abs(values[i]-last[i]);
        }
        double diff=last==null?999:sum/512d;
        last=values;
        return (purple/(double)n,diff);
    }
    public Frame? Read(Rectangle screen, Box[] layout)
    {
        if(!GameVisible(screen))return null;
        var bars=layout.Skip(1).Select(b=>{using var img=Grab(b.Pixels(screen));return Measure(img);}).ToArray();
        using var vote=Grab(layout[0].Pixels(screen));
        if(!GameVisible(screen))return null;
        var (purple,diff)=Analyze(vote);
        string? data=null;
        if(purple>=.003||diff>=14)
        {
            using var ms=new MemoryStream();
            vote.Save(ms,ImageFormat.Png);
            data=Convert.ToBase64String(ms.ToArray());
        }
        return new(bars,data,purple);
    }
}

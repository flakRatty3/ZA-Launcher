using System;
using System.Drawing;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Reflection;
[assembly: AssemblyTitle("Lumiose Online update")]
class UpdatePrompt : Form {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    FlowLayoutPanel list=new FlowLayoutPanel();
    int width;
    Color blue=Color.FromArgb(24,72,168);
    void Line(string s,float size,bool bold) {
        list.Controls.Add(new Label { AutoSize=true,Text=s,UseMnemonic=false,MaximumSize=new Size(width,0),
            ForeColor=bold?Color.FromArgb(14,40,85):Color.FromArgb(47,66,94),
            Font=new Font("Segoe UI",size,bold?FontStyle.Bold:FontStyle.Regular), Margin=new Padding(0,5,0,10) });
    }
    Button Choice(string caption, bool apply){
        var b=new Button {Text=caption,MinimumSize=new Size(width,0),FlatStyle=FlatStyle.Flat,
            ForeColor=apply?Color.White:blue,BackColor=apply?blue:Color.White,Font=new Font("Segoe UI",11,FontStyle.Bold),
            Padding=new Padding(6),AutoSize=true,Margin=new Padding(0,5,0,5),
            DialogResult=apply?DialogResult.OK:DialogResult.Cancel};
        list.Controls.Add(b);return b;
    }
    UpdatePrompt(int rev, uint code, string kind) {
        Text="Lumiose Online  |  Update";
        StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.None;
        BackColor=Color.FromArgb(245,248,255);
        float scale;using(var g=CreateGraphics())scale=g.DpiX/96f;
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        int padding=(int)(24*scale);
        ClientSize=new Size(Math.Min(area.Width-44,(int)(570*scale)),Math.Min(area.Height-80,(int)(570*scale)));
        width=ClientSize.Width-SystemInformation.VerticalScrollBarWidth-2*padding-4;
        list.Dock=DockStyle.Fill;list.AutoScroll=true;list.WrapContents=false;
        list.FlowDirection=FlowDirection.TopDown;list.Padding=new Padding(padding);
        Controls.Add(list);
        Line("LUMIOSE ONLINE     /     WINDOWS",10,true);
        bool full=kind=="full";
        Line(full?"A full launcher update is needed":kind=="both"?"Launcher and game mod update":kind=="mod"?"Game mod update":"Launcher update",19,true);
        Line(String.Format("Launcher revision {0}   •   Mod {1}.{2}.{3} build {4}",rev,code>>24,(code>>16)&255,(code>>8)&255,code&255),11,true);
        if(full){
            Line("Your current installation needs additional files. Open the official Windows download and keep your existing saves and game files.",11,false);
            Line("Use the complete Windows package. You will not need a separate mod download.",11,false);
        }else{
            Line("Lumiose will check both parts together and download only the files this installation needs.",11,false);
            Line("Keep the launcher open. It may restart once and rebuild game files automatically. Your saves stay in place.",11,false);
        }
        AcceptButton=Choice(full?"Get full update":"Update",true);
        CancelButton=Choice("Close for now",false);
        list.PerformLayout();
        ClientSize=new Size(ClientSize.Width,Math.Min(area.Height-80,list.Controls[list.Controls.Count-1].Bottom+padding));
        MinimumSize=Size;MaximumSize=Size;
    }
    [STAThread] static int Main(string[] args){
        int rev;uint code;
        if(args.Length!=3||!int.TryParse(args[0],out rev)||rev<0||rev>65535||!uint.TryParse(args[1],out code)||
            Array.IndexOf(new[]{"full","launcher","both","mod"},args[2])<0)return 2;
        SetProcessDPIAware();Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        using(var w=new UpdatePrompt(rev,code,args[2]))return w.ShowDialog()==DialogResult.OK?0:1;
    }
}

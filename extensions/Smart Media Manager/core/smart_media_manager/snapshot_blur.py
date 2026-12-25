"""Snapshot Blur: manually selected normalized rectangles, single or bulk."""
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk, ImageFilter

SUPPORTED_EXTS={".png",".jpg",".jpeg",".webp",".bmp"}

def apply_blur(image,boxes,radius):
    out=image.copy()
    w,h=out.size
    for nx1,ny1,nx2,ny2 in boxes:
        x1,x2=sorted(max(0,min(w,int(n*w))) for n in (nx1,nx2))
        y1,y2=sorted(max(0,min(h,int(n*h))) for n in (ny1,ny2))
        if x2-x1>2 and y2-y1>2:
            out.paste(out.crop((x1,y1,x2,y2)).filter(ImageFilter.GaussianBlur(radius=radius)),(x1,y1))
    return out

def save_batch(files,output,boxes,radius,notify=lambda i,n:None):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    count=0
    for source in files:
        source=Path(source)
        dest=output/source.name
        with Image.open(source) as im:
            result=apply_blur(im.convert("RGBA"),boxes,radius)
        if dest.suffix.lower() in (".jpg",".jpeg",".bmp"):
            result=result.convert("RGB")
        # Do not overwrite previously exported images.
        with dest.open("xb") as stream:
            try:
                result.save(stream,format=Image.registered_extensions()[dest.suffix.lower()],quality=95)
            except Exception:
                stream.close()
                dest.unlink()
                raise
        count+=1
        notify(count,len(files))
    return count

class SnapshotBlurTab(ttk.Frame):
    def __init__(self,master,prefs):
        super().__init__(master,padding=10)
        self.running=False
        self.files=[]
        self.orig_img=None
        self.boxes=[]
        self.photo=None
        self.bounds=(0,0,1,1)
        self.start=None
        self.rect=None
        self.events=queue.Queue()
        self.status=tk.StringVar(value="Open an image or folder")
        self.radius=tk.IntVar(value=15)
        self.controls=[]
        top=ttk.Frame(self); top.pack(fill="x")
        for title,command in (("Open Single Image",self.open_single),("Open Folder (Bulk)",self.open_folder),("Undo",self.undo),("Clear All",self.clear)):
            btn=ttk.Button(top,text=title,command=command)
            btn.pack(side="left",padx=3); self.controls.append(btn)
        opts=ttk.Frame(self); opts.pack(fill="x",pady=5)
        ttk.Label(opts,text="Blur Intensity").pack(side="left")
        slider=tk.Scale(opts,from_=1,to=60,orient="horizontal",variable=self.radius,length=180,command=lambda _:self.render())
        slider.pack(side="left"); self.controls.append(slider)
        save=ttk.Button(opts,text="Save / Process",command=self.save)
        save.pack(side="right"); self.controls.append(save)
        self.canvas=tk.Canvas(self,bg="#141414",highlightthickness=0,cursor="cross")
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>",lambda _:self.render())
        self.canvas.bind("<ButtonPress-1>",self.down)
        self.canvas.bind("<B1-Motion>",self.drag)
        self.canvas.bind("<ButtonRelease-1>",self.up)
        ttk.Label(self,textvariable=self.status).pack(fill="x")
        self.after(100,self.poll)

    def load(self,files):
        if not files:
            return
        try:
            with Image.open(files[0]) as im:
                image=im.convert("RGBA")
        except Exception as exc:
            messagebox.showerror("Snapshot Blur",str(exc))
            return
        self.files=files; self.orig_img=image; self.boxes=[]
        self.update_status(); self.render()

    def open_single(self):
        path=filedialog.askopenfilename(filetypes=[("Images","*.png *.jpg *.jpeg *.webp *.bmp")])
        if path:
            self.load([Path(path)])

    def open_folder(self):
        path=filedialog.askdirectory()
        if path:
            files=sorted(p for p in Path(path).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS)
            if not files:
                messagebox.showinfo("Snapshot Blur","No supported images in this folder.")
            self.load(files)

    def update_status(self):
        self.status.set(f"{len(self.files)} image(s) | Selected areas: {len(self.boxes)}")

    def render(self):
        if self.orig_img is None:
            return
        cw,ch=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        image=apply_blur(self.orig_img,self.boxes,self.radius.get())
        w,h=image.size
        scale=min(cw/w,ch/h)
        dw,dh=max(1,int(w*scale)),max(1,int(h*scale))
        x,y=(cw-dw)//2,(ch-dh)//2
        self.bounds=x,y,dw,dh
        self.photo=ImageTk.PhotoImage(image.resize((dw,dh),Image.Resampling.LANCZOS),master=self.canvas)
        self.canvas.delete("all")
        self.canvas.create_image(x,y,anchor="nw",image=self.photo)
        for a,b,c,d in self.boxes:
            self.canvas.create_rectangle(x+a*dw,y+b*dh,x+c*dw,y+d*dh,outline="#00e5ff",dash=(4,4))
        self.rect=None

    def down(self,event):
        if self.orig_img is None or self.running:
            return
        self.start=event.x,event.y
        self.rect=self.canvas.create_rectangle(*self.start,*self.start,outline="#ff5252",dash=(4,2))

    def drag(self,event):
        if self.rect is not None:
            self.canvas.coords(self.rect,*self.start,event.x,event.y)

    def up(self,event):
        if self.rect is None or self.start is None:
            return
        self.canvas.delete(self.rect); self.rect=None
        x,y,w,h=self.bounds
        a,c=sorted(max(0,min(w,v-x)) for v in (self.start[0],event.x))
        b,d=sorted(max(0,min(h,v-y)) for v in (self.start[1],event.y))
        if c-a>=5 and d-b>=5:
            self.boxes.append((a/w,b/h,c/w,d/h))
        self.start=None
        self.update_status(); self.render()

    def undo(self):
        if self.boxes:
            self.boxes.pop(); self.update_status(); self.render()

    def clear(self):
        self.boxes.clear(); self.update_status(); self.render()

    def save(self):
        if self.running:
            return
        if not self.files or not self.boxes:
            messagebox.showinfo("Snapshot Blur","Open media and draw at least one blur rectangle.")
            return
        files=tuple(self.files); boxes=tuple(self.boxes); radius=self.radius.get()
        output=files[0].parent/"output_blurred"
        if any((output/p.name).exists() for p in files):
            messagebox.showerror("Snapshot Blur","Existing blurred outputs found. Move them before processing again.")
            return
        self.running=True
        for widget in self.controls:
            widget.configure(state="disabled")
        def work():
            try:
                count=save_batch(files,output,boxes,radius,lambda i,n:self.events.put(("progress",f"Processing {i}/{n}")))
                self.events.put(("done",f"Saved {count} images to {output}"))
            except Exception as exc:
                self.events.put(("error",str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll(self):
        while True:
            try:
                kind,value=self.events.get_nowait()
            except queue.Empty:
                break
            self.status.set(value)
            if kind!="progress":
                self.running=False
                for widget in self.controls:
                    widget.configure(state="normal")
                if kind=="error":
                    messagebox.showerror("Snapshot Blur",value)
        self.after(100,self.poll)

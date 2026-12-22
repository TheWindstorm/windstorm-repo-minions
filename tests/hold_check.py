import sys,os,json,tempfile,time,subprocess
sys.dont_write_bytecode=True; sys.path.insert(0,sys.argv[1]); import hold as H
def at(s): return time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(time.time()+s))
E=at(3600)
with tempfile.TemporaryDirectory() as t:
    os.environ["WINDSTORM_HOME"]=t; d=H.folder()
    H.hold("pit-stop","0.6.5","limit-screen",60,"Le compte é 日","step",900,"machine",detail=["a"],ends=E); p=d+"/pit-stop.limit-screen.json"
    a=json.load(open(p)); a["since"]="2026-12-20T00:00:00Z"; open(p,"w").write(json.dumps(a)+"\n")
    H.hold("pit-stop","0.6.5","limit-screen",59,"c"*500,"s"*500,900,"machine",ends=E); b=json.load(open(p))
    assert b["since"]=="2026-12-20T00:00:00Z" and b["count"]==59 and len(b["cause"])==120 and len(b["step"])==160
    open(p,"w").write("{half"); H.hold("pit-stop","0.6.5","limit-screen",1,"é","s",900,"machine",ends=E); assert open(p,"rb").read().isascii()
    H.ran("pit-stop","0.6.5",900)
    for bad in ("../x","A","","a.b","ran"):
        try: H.hold("pit-stop","1",bad,1,"c","s",1,"other"); raise SystemExit("took "+bad)
        except ValueError: pass
    if os.name!="nt": assert oct(os.stat(d).st_mode)[-3:]=="700" and oct(os.stat(p).st_mode)[-3:]=="600"; out=subprocess.run("cat "+d+"/*.json",shell=True,stdout=subprocess.PIPE).stdout
    else: out=subprocess.run(["powershell","-NoProfile","-Command",f'Get-Content "{d}\\*.json"'],stdout=subprocess.PIPE).stdout
    assert [json.loads(l)["kind"] for l in out.splitlines()]==["hold","ran"], out
    # rule 76: on Windows no mode is asked for: exactly 0o700 there writes a protected access list for the owner alone
    asked=[]; real,plat=os.makedirs,sys.platform
    os.makedirs=lambda *a,**k:(asked.append((len(a),k)),real(*a,**k))[1]
    try:
        for sys.platform in ("win32","linux"): H.ran("pit-stop","0.6.5",900)
    finally: os.makedirs,sys.platform=real,plat
    assert asked==[(1,{"exist_ok":True}),(1,{"mode":0o700,"exist_ok":True})], asked
    if os.name=="nt":
        def shut(x):
            o=subprocess.run(["powershell","-NoProfile","-Command",f"(Get-Acl -LiteralPath '{x}').AreAccessRulesProtected"],stdout=subprocess.PIPE).stdout.decode().strip()
            assert o in ("True","False"), "NOT READ: "+repr(o); return o
        os.mkdir(t+"\\control",0o700); print("a folder made with mode 0o700 is protected here:",shut(t+"\\control")); os.rmdir(t+"\\control")
        assert shut(d)=="False", "the holds folder has a protected access list"
    H.end("pit-stop","limit-screen"); H.end("pit-stop","limit-screen"); assert sorted(os.listdir(d))==["pit-stop.ran.json"]
    u="02a2cd10-7de4-4137-b1e4-434fbfa5ea95"
    H.hold("pit-stop","1","limit-screen",1,"c","s",900,"session",session=u); H.hold("pit-stop","1","limit-screen",1,"c","s",900,"session",session="ff"+u[2:])
    x=json.load(open(d+"/pit-stop.limit-screen-02a2cd10.json")); assert (x["scope"],x["session"])==("session",u) and len(os.listdir(d))==3
    H.end("pit-stop","limit-screen",u); assert len(os.listdir(d))==2
    for sc,se in (("session",None),("machine",u),("all",None)):
        try: H.hold("pit-stop","1","x",1,"c","s",1,sc,session=se,ends=E if sc=="machine" else None); raise SystemExit("took "+sc)
        except ValueError: pass
    # a hold on the whole machine always says when it ends; the two others never do
    n=sorted(os.listdir(d))
    for sc,se,e in [("machine",None,x) for x in (None,"","tomorrow",at(3600)[:-1],at(3600)[:10],"2099-02-30T00:00:00Z","2099-1-2T00:00:00Z",at(-60),4102444800)]+[("other",None,E),("session",u,E)]:
        try: H.hold("pit-stop","1","y",1,"c","s",1,sc,session=se,ends=e)
        except ValueError: continue
        raise SystemExit("took %s with ends %r"%(sc,e))
    assert sorted(os.listdir(d))==n
    H.hold("pit-stop","1","load",60,"c","s",900,"machine",ends=E); assert json.load(open(d+"/pit-stop.load.json"))["ends"]==E
print("hold.py ok on",sys.platform,sys.version.split()[0])

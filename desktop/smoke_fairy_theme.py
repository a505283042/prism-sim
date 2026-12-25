"""Opt-in native Fairy lifecycle smoke; public fixtures are synthetic."""
import argparse, struct, shutil, tempfile, subprocess
from pathlib import Path

def make_asti(path,w,h,cf,c):
    pixels=struct.pack('<H',c)*(w*h)+(b'\xff'*(w*h) if cf==4 else b'')
    path.write_bytes(struct.pack('<4sHHHBBI',b'ASTI',1,w,h,cf,0,len(pixels))+pixels)

def fixture(sd,firmware,broken,assets):
    fonts=sd/'aster/fonts';fonts.mkdir(parents=True)
    (sd/'aster/apps').mkdir();(sd/'aster/system/kv').mkdir(parents=True)
    for f in (firmware/'resources/fonts').glob('ui_*.cpfont'):shutil.copy2(f,fonts/f.name)
    root=sd/'prism/themes/fairy'
    if assets:
        shutil.copytree(assets,root)
        return
    root.mkdir(parents=True)
    data=bytearray(struct.pack('<4sHHHBB',b'PRAC',1,460,460,2,5))
    for k in range(2):
        data.extend(struct.pack('<hhB3x',330+k*60,355,10 if k==0 else 8))
        # Actor 0 deliberately exceeds the 32 KiB read budget; actor 1 fits.
        w,h=(128,112) if k==0 else (24,24)
        for s in range(5):
            data.extend(struct.pack('<HHHhh',w,h,2,w//2,h))
            for i in range(2):
                make_asti(root/f'a{k}_{s}_{i:03}.asti',w,h,4,0xf800 if i==0 else 0x001f)
    (root/'scene.prac').write_bytes(data)
    for key in ('day','night'):make_asti(root/(key+'.asti'),460,460,3,0x07e0)
    if broken in ('layout','bad_layout','bad_layer'):
        # The independent wire fixture checks custom names, order, position,
        # primitive shadow, and a non-clickable foreground above both actors.
        (root/'day.asti').rename(root/'sky.asti')
        (root/'night.asti').rename(root/'moon.asti')
        (root/'actors').mkdir()
        for k,prefix in enumerate(('hero','pet')):
            for state in range(5):
                for frame in range(2):
                    (root/f'a{k}_{state}_{frame:03}.asti').rename(root/f'actors/{prefix}_{state}_{frame:03}.asti')
        layers=[
            (1,255,3,255,0,0,460,460,0,b'sky.asti',b'moon.asti'),
            (4,255,3,255,450,350,8,8,0xffff00,b'',b''),
            (2,0,3,255,320,355,0,0,0,b'actors/hero',b''),
            (2,1,3,255,410,355,0,0,0,b'actors/pet',b''),
            (3,255,3,255,275,245,12,12,0,b'front-day.asti',b'front-night.asti')
        ]
        wire=bytearray(struct.pack('<4sHHHBBI',b'PRSC',1,460,460,len(layers),0,0))
        for layer in layers:wire.extend(struct.pack('<BBBBhhHHI48s48s',*layer))
        if broken=='bad_layout':wire[0]=0
        (root/'scene.prsc').write_bytes(wire)
        if broken!='bad_layer':
            make_asti(root/'front-day.asti',12,12,4,0xf81f)
            make_asti(root/'front-night.asti',12,12,4,0xfbe0)
    if broken=='mount':
        (root/'a0_0_000.asti').write_bytes(b'corrupt')
    elif broken=='stream':
        for s in range(5):
            (root/f'a0_{s}_001.asti').write_bytes(b'corrupt')

def smoke(core,firmware,broken=None,assets=None):
    with tempfile.TemporaryDirectory(prefix='fairy-shell-') as d:
        sd=Path(d);fixture(sd,firmware,broken,assets)
        data=b'I 1\nC\nR\n'+b'T 16\n'*40+b'F ?\nF fairy\n'+b'T 16\n'*100+b'F ?\nF flux\n'+b'T 16\n'*40+b'F ?\nQ\n'
        r=subprocess.run([str(core),'460','460',str(sd)],input=data,capture_output=True,timeout=60)
        assert r.returncode==0,r.stderr.decode(errors='replace')
        offset=0;ids=[];green=0;actor_colors=[set(),set()];front=set();shadow=set()
        composed=broken=='layout'
        while offset<len(r.stdout):
            magic,kind,n=struct.unpack_from('<III',r.stdout,offset);assert magic==0x4d495341;offset+=12
            b=r.stdout[offset:offset+n];assert len(b)==n;offset+=n
            if kind==2 and b.startswith(b'theme\t'):ids.append(b.split(b'\t',1)[1].decode())
            if kind==1:
                w,h=struct.unpack_from('<II',b);assert (w,h)==(460,460)
                if struct.unpack_from('<H',b,8+2*(5*460+5))[0]==0x07e0:
                    green+=1
                    for k,(x,y) in enumerate(((258,250),(419,340)) if composed else ((280,250),(398,340))):
                        actor_colors[k].add(struct.unpack_from('<H',b,8+2*(y*460+x))[0])
                    if composed:
                        front.add(struct.unpack_from('<H',b,8+2*(250*460+280))[0])
                        shadow.add(struct.unpack_from('<H',b,8+2*(354*460+453))[0])
        success=broken in (None,'layout')
        expect=['flux','fairy' if success else 'flux','flux']
        assert ids==expect,(ids,expect,r.stderr.decode(errors='replace'))
        if not assets and (success or broken=='stream'):assert green>0,'Fairy background never submitted'
        if success and not assets:
            for k,colors in enumerate(actor_colors):
                assert {0xf800,0x001f}<=colors,('actor animation not shown',k,colors)
        if composed:
            assert len(front&{0xf81f,0xfbe0})>0,('foreground not composited',front)
            assert 0xffe0 in shadow,('shadow not composited',shadow)
        print('PASS', 'local assets' if assets else 'manifest layout / z order' if composed else broken+' rollback' if broken else 'legacy actors / split read / FLUX return',ids)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--core',type=Path,required=True);p.add_argument('--firmware',type=Path,required=True)
    p.add_argument('--assets',type=Path,help='Optional private extracted fairy directory (not uploaded)')
    a=p.parse_args();core=a.core.resolve();firmware=a.firmware.resolve()
    for mode in (None,'mount','stream','layout','bad_layout','bad_layer'):smoke(core,firmware,mode)
    if a.assets:smoke(core,firmware,assets=a.assets.resolve())

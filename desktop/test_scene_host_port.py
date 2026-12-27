"""Thread and actual firmware QoS gates, without LVGL or physical playback."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
FW=Path(os.environ.get("ASTER_FIRMWARE",ROOT.parent/"PrismOS"))
NATIVE=ROOT/"desktop/native"
HARNESS=r"""
#include "scene_host_port.h"
#include "prism_scene_host.h"
#include "aster_audio_io_qos.h"
#include <assert.h>
#include <stdatomic.h>
#include <time.h>
static atomic_bool cancel, passed;
uint64_t aster_os_uptime_ms(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;
}
void aster_os_sleep_ms(uint32_t ms) {
    struct timespec t={ms/1000,(long)(ms%1000)*1000000}; nanosleep(&t,NULL);
}
static void worker(void *ctx) {
    (void)ctx; atomic_store(&passed,aster_audio_io_qos_wait(&cancel));
}
int main(void) {
    aster_os_task_t t={0}; const aster_os_task_config_t cfg={.name="test",.stack_bytes=6144};
    assert(scene_host_watermarks(10,100));
    assert(!aster_audio_qos_permit_kind(ASTER_QOS_ANIMATION));
    assert(!scene_host_task_start(&t,&cfg,worker,NULL));
    aster_os_sleep_ms(20); assert(scene_host_task_join(&t,0)!=0 && t.handle);
    assert(scene_host_watermarks(100,10)); aster_os_sleep_ms(20);
    assert(scene_host_task_join(&t,0)!=0 && t.handle); /* compressed gate */
    assert(scene_host_watermarks(100,100));
    assert(!scene_host_task_join(&t,500) && !t.handle && atomic_load(&passed));
    assert(scene_host_watermarks(10,100));
    atomic_store(&passed,false);
    assert(!scene_host_task_start(&t,&cfg,worker,NULL));
    atomic_store(&cancel,true);
    assert(!scene_host_task_join(&t,500) && !atomic_load(&passed));
    assert(scene_host_delay(100) && !prism_scene_host_read_delay(&cancel));
    assert(!scene_host_delay(101) && !scene_host_watermarks(101,100));
    assert(scene_host_watermarks(-1,-1));
    assert(aster_audio_qos_permit_kind(ASTER_QOS_ANIMATION));
    return 0;
}
"""
class SceneHostPort(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc") and os.name=="posix","POSIX host compiler required")
    def test_threads_watermarks_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp); source=path/"test.c"; source.write_text(HARNESS)
            binary=path/"test"
            subprocess.run(["cc","-std=gnu11","-Wall","-Wextra","-Werror","-pthread",
                "-DASTER_S31_AUDIO_QOS=1","-DPRISM_AUDIO_PRIORITY_LOAD=1",
                "-I",str(NATIVE),"-I",str(FW/"systems/zephyr/ui/launcher"),
                "-I",str(FW/"common/audio"),"-I",str(FW/"common/port"),"-I",str(FW/"contract/include"),
                str(source),str(NATIVE/"scene_host_port.c"),str(FW/"common/audio/aster_audio_qos.c"),
                "-o",str(binary)],check=True)
            subprocess.run([str(binary)],check=True,timeout=5)

if __name__=="__main__": unittest.main()

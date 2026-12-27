/* SPDX-License-Identifier: MIT */
/* Actual native worker + shared QoS policy. Watermarks are injected, not
 * measurements of Qt audio or S31 DMA. */
#include "scene_host_port.h"
#include "prism_scene_host.h"
#include "aster_audio_prefetch.h"
#include "aster_audio_qos.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <errno.h>
#ifdef _WIN32
#include <windows.h>
#include <process.h>
#else
#include <pthread.h>
#include <time.h>
#endif

typedef struct {
    aster_os_task_fn fn;
    void *context;
#ifdef _WIN32
    HANDLE thread;
#else
    pthread_t thread;
    atomic_bool done;
#endif
} host_task_t;
#ifdef _WIN32
static unsigned __stdcall run(void *ctx)
#else
static void *run(void *ctx)
#endif
{
    host_task_t *t=ctx;
    t->fn(t->context);
#ifdef _WIN32
    return 0;
#else
    atomic_store(&t->done,true);
    return NULL;
#endif
}
int scene_host_task_start(aster_os_task_t *task,const aster_os_task_config_t *config,
                           aster_os_task_fn entry,void *ctx)
{
    if(!task || task->handle || !config || !entry) return -EINVAL;
    host_task_t *t=calloc(1,sizeof(*t)); if(!t) return -ENOMEM;
    t->fn=entry; t->context=ctx;
    /* Host stack/priority are intentionally OS defaults, not emulated RTOS budgets. */
#ifdef _WIN32
    t->thread=(HANDLE)_beginthreadex(NULL,0,run,t,0,NULL);
    if(!t->thread) { free(t); return -EAGAIN; }
#else
    atomic_init(&t->done,false);
    int rc=pthread_create(&t->thread,NULL,run,t);
    if(rc) { free(t); return -rc; }
#endif
    task->handle=t; task->stack_actual=ASTER_OS_STACK_INTERNAL;
    task->stack_min_bytes=UINT32_MAX;
    return 0;
}
int scene_host_task_join(aster_os_task_t *task,uint32_t timeout)
{
    if(!task || !task->handle) return -EINVAL;
    host_task_t *t=task->handle;
#ifdef _WIN32
    DWORD r=WaitForSingleObject(t->thread,timeout==ASTER_OS_WAIT_FOREVER?INFINITE:timeout);
    if(r==WAIT_TIMEOUT) return -ETIMEDOUT;
    if(r!=WAIT_OBJECT_0) return -EIO;
    CloseHandle(t->thread);
#else
    if(timeout!=ASTER_OS_WAIT_FOREVER) {
        for(uint32_t waited=0;!atomic_load(&t->done);waited++) {
            if(waited>=timeout) return -ETIMEDOUT;
            struct timespec pause={.tv_nsec=1000000};
            (void)nanosleep(&pause,NULL);
        }
    }
    int rc=pthread_join(t->thread,NULL); if(rc) return -rc;
#endif
    task->handle=NULL; free(t); return 0;
}
#ifdef _WIN32
static SRWLOCK files=SRWLOCK_INIT;
void scene_host_files_lock(void) { AcquireSRWLockExclusive(&files); }
void scene_host_files_unlock(void) { ReleaseSRWLockExclusive(&files); }
#else
static pthread_mutex_t files=PTHREAD_MUTEX_INITIALIZER;
void scene_host_files_lock(void) { (void)pthread_mutex_lock(&files); }
void scene_host_files_unlock(void) { (void)pthread_mutex_unlock(&files); }
#endif
static atomic_int compressed=ATOMIC_VAR_INIT(-1),delay_ms;
bool scene_host_watermarks(int pcm,int comp)
{
    if(pcm< -1 || pcm>100 || comp< -1 || comp>100) return false;
    atomic_store(&compressed,comp);
    aster_audio_qos_publish(pcm>=0,pcm>=0?(uint32_t)pcm:0u,100);
    return true;
}
bool scene_host_delay(int ms)
{
    if(ms<0 || ms>100) return false;
    atomic_store(&delay_ms,ms); return true;
}
bool aster_audio_prefetch_window(aster_audio_prefetch_window_t *out)
{
    if(!out) return false;
    int fill=atomic_load(&compressed);
    *out=(aster_audio_prefetch_window_t){.active=fill>=0,
        .buffered_bytes=fill>=0?(uint32_t)fill:0u,.capacity_bytes=100};
    return true;
}
bool prism_scene_host_read_delay(const atomic_bool *cancel)
{
    int ms=atomic_load(&delay_ms);
    for(int i=0;i<ms;i+=5) {
        if(cancel && atomic_load(cancel)) return false;
        aster_os_sleep_ms((uint32_t)(ms-i<5?ms-i:5));
    }
    return !cancel || !atomic_load(cancel);
}

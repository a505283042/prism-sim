/* SPDX-License-Identifier: MIT */
#ifndef SCENE_HOST_PORT_H
#define SCENE_HOST_PORT_H
#include "aster_os.h"
int scene_host_task_start(aster_os_task_t *,const aster_os_task_config_t *,aster_os_task_fn,void *);
int scene_host_task_join(aster_os_task_t *,uint32_t);
void scene_host_files_lock(void);
void scene_host_files_unlock(void);
bool scene_host_watermarks(int pcm,int compressed);
bool scene_host_delay(int ms);
#endif

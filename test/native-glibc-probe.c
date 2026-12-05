#define _GNU_SOURCE
#include <node_api.h>
#include <malloc.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>

static unsigned long long read_status_kb(const char *key) {
  char data[8192];
  int descriptor = open("/proc/self/status", O_RDONLY);
  if (descriptor < 0) return 0;
  ssize_t length = read(descriptor, data, sizeof(data) - 1u);
  close(descriptor);
  if (length <= 0) return 0;
  data[length] = '\0';

  size_t key_length = strlen(key);
  for (size_t i = 0; i + key_length < (size_t)length; i++) {
    if ((i == 0 || data[i - 1] == '\n') &&
        strncmp(data + i, key, key_length) == 0) {
      size_t j = i + key_length;
      while (data[j] == ' ' || data[j] == '\t') j++;
      unsigned long long value = 0;
      while (data[j] >= '0' && data[j] <= '9')
        value = value * 10u + (unsigned long long)(data[j++] - '0');
      return value;
    }
  }
  return 0;
}

static napi_status set_number(napi_env env, napi_value object, const char *name, double number) {
  napi_value value;
  napi_status status = napi_create_double(env, number, &value);
  if (status != napi_ok) return status;
  return napi_set_named_property(env, object, name, value);
}

static napi_value heap_snapshot(napi_env env) {
  struct mallinfo2 info = mallinfo2();
  napi_value object;
  if (napi_create_object(env, &object) != napi_ok) return NULL;

  if (set_number(env, object, "arena", (double)info.arena) != napi_ok ||
      set_number(env, object, "uordblks", (double)info.uordblks) != napi_ok ||
      set_number(env, object, "fordblks", (double)info.fordblks) != napi_ok ||
      set_number(env, object, "keepcost", (double)info.keepcost) != napi_ok ||
      set_number(env, object, "VmRSS_kB", (double)read_status_kb("VmRSS:")) != napi_ok ||
      set_number(env, object, "RssAnon_kB", (double)read_status_kb("RssAnon:")) != napi_ok)
    return NULL;
  return object;
}

static napi_value snapshot_callback(napi_env env, napi_callback_info info) {
  (void)info;
  return heap_snapshot(env);
}

static napi_value trim_callback(napi_env env, napi_callback_info info) {
  (void)info;
  int result = malloc_trim(0);
  napi_value object = heap_snapshot(env);
  if (!object) return NULL;
  if (set_number(env, object, "trimReturn", (double)result) != napi_ok) return NULL;
  return object;
}

static napi_value initialize(napi_env env, napi_value exports) {
  napi_value snapshot;
  napi_value trim;
  if (napi_create_function(env, "snapshot", NAPI_AUTO_LENGTH, snapshot_callback, NULL, &snapshot) != napi_ok)
    return NULL;
  if (napi_create_function(env, "trim", NAPI_AUTO_LENGTH, trim_callback, NULL, &trim) != napi_ok)
    return NULL;
  if (napi_set_named_property(env, exports, "snapshot", snapshot) != napi_ok)
    return NULL;
  if (napi_set_named_property(env, exports, "trim", trim) != napi_ok)
    return NULL;
  return exports;
}

NAPI_MODULE(NODE_GYP_MODULE_NAME, initialize)

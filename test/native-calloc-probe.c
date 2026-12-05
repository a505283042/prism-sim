#define _GNU_SOURCE
#include <dlfcn.h>
#include <malloc.h>
#include <pthread.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <stdlib.h>

extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void __libc_free(void *);

#define TABLE_CAPACITY 16384u
#define EMPTY 0u
#define USED 1u
#define TOMBSTONE 2u

static const size_t target_sizes[] = {846400u, 423200u, 210000u};
#define TARGET_COUNT (sizeof(target_sizes) / sizeof(target_sizes[0]))

struct entry {
  void *pointer;
  unsigned char state;
  unsigned char target;
};

static struct entry entries[TABLE_CAPACITY];
static pthread_mutex_t table_mutex = PTHREAD_MUTEX_INITIALIZER;
static void *(*next_calloc)(size_t, size_t);
static void *(*next_realloc)(void *, size_t);
static void (*next_free)(void *);
static __thread int resolving;

static unsigned long long allocations[TARGET_COUNT];
static unsigned long long releases[TARGET_COUNT];
static unsigned long long live[TARGET_COUNT];
static unsigned long long peak_live[TARGET_COUNT];
static unsigned long long overflow[TARGET_COUNT];

static int target_index(size_t size) {
  for (size_t i = 0; i < TARGET_COUNT; i++) {
    if (target_sizes[i] == size) return (int)i;
  }
  return -1;
}

static size_t pointer_hash(void *pointer) {
  uintptr_t value = (uintptr_t)pointer;
  value >>= 4;
  value ^= value >> 17;
  value *= (uintptr_t)0xed5ad4bbU;
  value ^= value >> 11;
  return (size_t)value & (TABLE_CAPACITY - 1u);
}

static void resolve_symbols(void) {
  if (resolving || (next_calloc && next_realloc && next_free)) return;
  resolving = 1;
  if (!next_calloc) next_calloc = dlsym(RTLD_NEXT, "calloc");
  if (!next_realloc) next_realloc = dlsym(RTLD_NEXT, "realloc");
  if (!next_free) next_free = dlsym(RTLD_NEXT, "free");
  resolving = 0;
}

static void record_allocation(void *pointer, size_t size) {
  int index = target_index(size);
  if (!pointer || index < 0) return;

  pthread_mutex_lock(&table_mutex);
  size_t start = pointer_hash(pointer);
  size_t tombstone = TABLE_CAPACITY;
  for (size_t step = 0; step < TABLE_CAPACITY; step++) {
    size_t slot = (start + step) & (TABLE_CAPACITY - 1u);
    if (entries[slot].state == USED && entries[slot].pointer == pointer) {
      entries[slot].target = (unsigned char)index;
      pthread_mutex_unlock(&table_mutex);
      return;
    }
    if (entries[slot].state == TOMBSTONE && tombstone == TABLE_CAPACITY)
      tombstone = slot;
    if (entries[slot].state == EMPTY) {
      if (tombstone != TABLE_CAPACITY) slot = tombstone;
      entries[slot].pointer = pointer;
      entries[slot].target = (unsigned char)index;
      entries[slot].state = USED;
      allocations[index]++;
      live[index]++;
      if (live[index] > peak_live[index]) peak_live[index] = live[index];
      pthread_mutex_unlock(&table_mutex);
      return;
    }
  }
  overflow[index]++;
  pthread_mutex_unlock(&table_mutex);
}

static int remove_allocation(void *pointer) {
  if (!pointer) return -1;
  pthread_mutex_lock(&table_mutex);
  size_t start = pointer_hash(pointer);
  for (size_t step = 0; step < TABLE_CAPACITY; step++) {
    size_t slot = (start + step) & (TABLE_CAPACITY - 1u);
    if (entries[slot].state == EMPTY) break;
    if (entries[slot].state == USED && entries[slot].pointer == pointer) {
      int index = entries[slot].target;
      entries[slot].pointer = NULL;
      entries[slot].state = TOMBSTONE;
      releases[index]++;
      if (live[index]) live[index]--;
      pthread_mutex_unlock(&table_mutex);
      return index;
    }
  }
  pthread_mutex_unlock(&table_mutex);
  return -1;
}

__attribute__((constructor))
static void initialize_probe(void) {
  resolve_symbols();
}

void *calloc(size_t count, size_t size) {
  if (resolving) return __libc_calloc(count, size);
  if (!next_calloc) resolve_symbols();
  void *pointer = next_calloc ? next_calloc(count, size) : __libc_calloc(count, size);
  if (count && size && count <= SIZE_MAX / size)
    record_allocation(pointer, count * size);
  return pointer;
}

void free(void *pointer) {
  if (resolving) {
    __libc_free(pointer);
    return;
  }
  if (!next_free) resolve_symbols();
  remove_allocation(pointer);
  if (next_free) next_free(pointer);
  else __libc_free(pointer);
}

void *realloc(void *pointer, size_t size) {
  if (resolving) return __libc_realloc(pointer, size);
  if (!next_realloc) resolve_symbols();
  int old_index = remove_allocation(pointer);
  void *replacement = next_realloc ? next_realloc(pointer, size) : __libc_realloc(pointer, size);
  if (!replacement && pointer && old_index >= 0) {
    record_allocation(pointer, target_sizes[old_index]);
    pthread_mutex_lock(&table_mutex);
    if (allocations[old_index]) allocations[old_index]--;
    if (releases[old_index]) releases[old_index]--;
    pthread_mutex_unlock(&table_mutex);
    return NULL;
  }
  if (replacement && size) record_allocation(replacement, size);
  return replacement;
}

static size_t append_text(char *buffer, size_t offset, const char *text) {
  while (*text) buffer[offset++] = *text++;
  return offset;
}

static size_t append_number(char *buffer, size_t offset, unsigned long long value) {
  char digits[32];
  size_t count = 0;
  do {
    digits[count++] = (char)('0' + (value % 10u));
    value /= 10u;
  } while (value && count < sizeof(digits));
  while (count) buffer[offset++] = digits[--count];
  return offset;
}

static unsigned long long status_kb(const char *key) {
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
      while (data[j] >= '0' && data[j] <= '9') {
        value = value * 10u + (unsigned long long)(data[j++] - '0');
      }
      return value;
    }
  }
  return 0;
}

static void report_heap(const char *phase, int trim_result) {
  struct mallinfo2 info = mallinfo2();
  char line[768];
  size_t offset = 0;
  offset = append_text(line, offset, "[glibc-heap] phase=");
  offset = append_text(line, offset, phase);
  if (trim_result >= 0) {
    offset = append_text(line, offset, " trim_return=");
    offset = append_number(line, offset, (unsigned long long)trim_result);
  }
  offset = append_text(line, offset, " arena=");
  offset = append_number(line, offset, (unsigned long long)info.arena);
  offset = append_text(line, offset, " uordblks=");
  offset = append_number(line, offset, (unsigned long long)info.uordblks);
  offset = append_text(line, offset, " fordblks=");
  offset = append_number(line, offset, (unsigned long long)info.fordblks);
  offset = append_text(line, offset, " keepcost=");
  offset = append_number(line, offset, (unsigned long long)info.keepcost);
  offset = append_text(line, offset, " VmRSS_kB=");
  offset = append_number(line, offset, status_kb("VmRSS:"));
  offset = append_text(line, offset, " RssAnon_kB=");
  offset = append_number(line, offset, status_kb("RssAnon:"));
  line[offset++] = '\n';
  write(STDERR_FILENO, line, offset);
}

static void report_allocations(void) {
  for (size_t i = 0; i < TARGET_COUNT; i++) {
    char line[512];
    size_t offset = 0;
    offset = append_text(line, offset, "[skia-alloc-probe] size=");
    offset = append_number(line, offset, (unsigned long long)target_sizes[i]);
    offset = append_text(line, offset, " allocs=");
    offset = append_number(line, offset, allocations[i]);
    offset = append_text(line, offset, " frees=");
    offset = append_number(line, offset, releases[i]);
    offset = append_text(line, offset, " live=");
    offset = append_number(line, offset, live[i]);
    offset = append_text(line, offset, " live_bytes=");
    offset = append_number(line, offset, live[i] * (unsigned long long)target_sizes[i]);
    offset = append_text(line, offset, " peak_live=");
    offset = append_number(line, offset, peak_live[i]);
    offset = append_text(line, offset, " table_overflow=");
    offset = append_number(line, offset, overflow[i]);
    line[offset++] = '\n';
    write(STDERR_FILENO, line, offset);
  }
}

__attribute__((destructor))
static void finalize_probe(void) {
  report_allocations();
  report_heap("before-trim", -1);
  int trim_result = malloc_trim(0);
  report_heap("after-trim", trim_result);
}

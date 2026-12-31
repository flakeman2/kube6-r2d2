// Enumerate Coral Edge TPU devices and verify libedgetpu can open a delegate.
// Build: gcc -o coral-check scripts/coral-check.c -ledgetpu
// Run:   sudo ./coral-check   (or as user `pi` in group `plugdev`)
#include <stdio.h>
#include <stddef.h>

struct edgetpu_device { int type; const char *path; };
struct edgetpu_option { const char *name; const char *value; };
extern struct edgetpu_device *edgetpu_list_devices(size_t *n);
extern void edgetpu_free_devices(struct edgetpu_device *);
extern void *edgetpu_create_delegate(int type, const char *name,
                                     const struct edgetpu_option *opts, size_t n);
extern void edgetpu_free_delegate(void *);
extern const char *edgetpu_version(void);

int main(void) {
  size_t n = 0;
  printf("libedgetpu version: %s\n", edgetpu_version());
  struct edgetpu_device *devices = edgetpu_list_devices(&n);
  printf("devices enumerated: %zu\n", n);
  for (size_t i = 0; i < n; ++i) {
    printf("  [%zu] type=%d (%s) path=%s\n", (int)i, devices[i].type,
           devices[i].type == 1 ? "USB" : "PCIe",
           devices[i].path ? devices[i].path : "(null)");
    void *delegate = edgetpu_create_delegate(devices[i].type, devices[i].path, NULL, 0);
    printf("  delegate: %s\n", delegate ? "OK (DFU firmware loaded / device ready)" : "FAILED");
    if (delegate) edgetpu_free_delegate(delegate);
  }
  edgetpu_free_devices(devices);
  return n ? 0 : 1;
}

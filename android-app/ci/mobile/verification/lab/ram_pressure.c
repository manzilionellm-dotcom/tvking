#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
/* Dedicated ephemeral x86_64 Android emulator. The host reserves 330 MiB for Android. */
int main(int argc, char **argv) {
  if (argc != 2) return 2;
  char *end = NULL;
  unsigned long mib = strtoul(argv[1], &end, 10);
  if (!end || *end || mib < 64 || mib > 320) return 2;
  const size_t size = (size_t)mib * 1024 * 1024;
  volatile uint8_t *memory = malloc(size);
  if (!memory) return 3;
  for (size_t offset = 0; offset < size; offset += 4096) memory[offset] = 1;
  /* A deadline also releases the memory when the host-side test is interrupted. */
  sleep(55);
  free((void *)memory);
  return 0;
}

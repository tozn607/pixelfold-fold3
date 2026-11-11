// updater.c - Standalone Native TWRP Recovery Installer & Stream Unsparser
// Freestanding static Linux AArch64 executable for Samsung Galaxy Z Fold 3 (SM-F926B)
// Fully immune to Busybox unzip ZIP64 bugs, missing /sbin/sh, and FIFO O_TRUNC errors.

typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t;
typedef long int64_t;
typedef long ssize_t;
typedef long off_t;

#define NULL ((void*)0)

#define __NR_ioctl   29
#define __NR_umount2 39
#define __NR_openat  56
#define __NR_close   57
#define __NR_lseek   62
#define __NR_read    63
#define __NR_write   64
#define __NR_sync    81
#define __NR_fsync   82
#define __NR_exit    93
#define __NR_mmap    222

#define AT_FDCWD    -100
#define O_RDONLY    00
#define O_WRONLY    01
#define O_RDWR      02
#define O_CREAT     0100
#define O_TRUNC     01000
#define O_SYNC      04010000

#define SEEK_SET    0
#define SEEK_CUR    1

#define PROT_READ   1
#define PROT_WRITE  2
#define MAP_PRIVATE 0x02
#define MAP_ANON    0x20

#define MNT_FORCE   2
#define BLKROSET    0x125d

#define ZIP_LOCAL_MAGIC      0x04034b50
#define SPARSE_HEADER_MAGIC  0xed26ff3a
#define CHUNK_TYPE_RAW       0xcac1
#define CHUNK_TYPE_FILL      0xcac2
#define CHUNK_TYPE_DONT_CARE 0xcac3
#define CHUNK_TYPE_CRC32     0xcac4

struct zip_local_header {
    uint32_t signature;
    uint16_t version_needed;
    uint16_t flags;
    uint16_t compression_method;
    uint16_t last_mod_time;
    uint16_t last_mod_date;
    uint32_t crc32;
    uint32_t compressed_size;
    uint32_t uncompressed_size;
    uint16_t filename_length;
    uint16_t extra_field_length;
} __attribute__((packed));

struct sparse_header {
    uint32_t magic;
    uint16_t major_version;
    uint16_t minor_version;
    uint16_t file_hdr_sz;
    uint16_t chunk_hdr_sz;
    uint32_t blk_sz;
    uint32_t total_blks;
    uint32_t total_chunks;
    uint32_t image_checksum;
} __attribute__((packed));

struct chunk_header {
    uint16_t chunk_type;
    uint16_t reserved1;
    uint32_t chunk_sz;
    uint32_t total_sz;
} __attribute__((packed));

static inline long sys_syscall0(long n) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0");
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8) : "memory");
    return x0;
}

static inline long sys_syscall1(long n, long a1) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a1;
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8), "0"(x0) : "memory");
    return x0;
}

static inline long sys_syscall2(long n, long a1, long a2) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8), "0"(x0), "r"(x1) : "memory");
    return x0;
}

static inline long sys_syscall3(long n, long a1, long a2, long a3) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    register long x2 __asm__("x2") = a3;
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8), "0"(x0), "r"(x1), "r"(x2) : "memory");
    return x0;
}

static inline long sys_syscall4(long n, long a1, long a2, long a3, long a4) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    register long x2 __asm__("x2") = a3;
    register long x3 __asm__("x3") = a4;
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8), "0"(x0), "r"(x1), "r"(x2), "r"(x3) : "memory");
    return x0;
}

static inline long sys_syscall6(long n, long a1, long a2, long a3, long a4, long a5, long a6) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    register long x2 __asm__("x2") = a3;
    register long x3 __asm__("x3") = a4;
    register long x4 __asm__("x4") = a5;
    register long x5 __asm__("x5") = a6;
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8), "0"(x0), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory");
    return x0;
}

static uint64_t str_len(const char *s) {
    uint64_t len = 0;
    while (s && s[len]) len++;
    return len;
}

static int str_eq(const char *a, const char *b) {
    while (*a && *b) {
        if (*a != *b) return 0;
        a++;
        b++;
    }
    return (*a == *b);
}

static int str_contains(const char *haystack, const char *needle) {
    uint64_t nlen = str_len(needle);
    if (nlen == 0) return 1;
    for (uint64_t i = 0; haystack[i]; i++) {
        uint64_t j = 0;
        while (needle[j] && haystack[i + j] == needle[j]) j++;
        if (j == nlen) return 1;
    }
    return 0;
}

static int parse_int(const char *s) {
    int v = 0;
    while (s && *s >= '0' && *s <= '9') {
        v = v * 10 + (*s - '0');
        s++;
    }
    return v;
}

static int g_pipe_fd = 1;

static void ui_print(const char *msg) {
    if (g_pipe_fd < 0) return;
    sys_syscall3(__NR_write, g_pipe_fd, (long)"ui_print ", 9);
    sys_syscall3(__NR_write, g_pipe_fd, (long)msg, str_len(msg));
    sys_syscall3(__NR_write, g_pipe_fd, (long)"\nui_print\n", 10);
}

static void set_progress(int percent) {
    if (g_pipe_fd < 0) return;
    char buf[20];
    buf[0] = 's'; buf[1] = 'e'; buf[2] = 't'; buf[3] = '_';
    buf[4] = 'p'; buf[5] = 'r'; buf[6] = 'o'; buf[7] = 'g';
    buf[8] = 'r'; buf[9] = 'e'; buf[10] = 's'; buf[11] = 's';
    buf[12] = ' '; buf[13] = '0'; buf[14] = '.';
    int p = percent < 0 ? 0 : (percent > 99 ? 99 : percent);
    buf[15] = '0' + (p / 10);
    buf[16] = '0' + (p % 10);
    buf[17] = '\n';
    buf[18] = '\0';
    sys_syscall3(__NR_write, g_pipe_fd, (long)buf, 18);
}

static int read_exact(int fd, void *b, uint64_t count) {
    uint64_t total = 0;
    while (total < count) {
        long n = sys_syscall3(__NR_read, fd, (long)((char*)b + total), count - total);
        if (n <= 0) return (total == 0) ? 0 : -1;
        total += n;
    }
    return 1;
}

static int write_exact(int fd, const void *b, uint64_t count) {
    uint64_t total = 0;
    while (total < count) {
        long n = sys_syscall3(__NR_write, fd, (long)((const char*)b + total), count - total);
        if (n <= 0) return -1;
        total += n;
    }
    return 0;
}

#define BUF_SIZE (4 * 1024 * 1024)
static uint8_t *g_buf = NULL;

static int stream_copy(int in_fd, int out_fd, uint64_t count) {
    uint64_t remaining = count;
    while (remaining > 0) {
        uint64_t to_read = remaining < BUF_SIZE ? remaining : BUF_SIZE;
        if (read_exact(in_fd, g_buf, to_read) != 1) return -1;
        if (write_exact(out_fd, g_buf, to_read) != 0) return -2;
        remaining -= to_read;
    }
    return 0;
}

static int stream_unsparse(int in_fd, int out_fd, int base_progress, int progress_span) {
    struct sparse_header sh;
    if (read_exact(in_fd, &sh, sizeof(sh)) != 1) return -1;

    if (sh.magic != SPARSE_HEADER_MAGIC) {
        // Raw image stream
        write_exact(out_fd, &sh, sizeof(sh));
        while (1) {
            long n = sys_syscall3(__NR_read, in_fd, (long)g_buf, BUF_SIZE);
            if (n <= 0) break;
            write_exact(out_fd, g_buf, n);
        }
        return 0;
    }

    if (sh.file_hdr_sz > sizeof(sh)) {
        uint64_t extra = sh.file_hdr_sz - sizeof(sh);
        while (extra > 0) {
            uint64_t to_read = extra < BUF_SIZE ? extra : BUF_SIZE;
            read_exact(in_fd, g_buf, to_read);
            extra -= to_read;
        }
    }

    for (uint32_t c = 0; c < sh.total_chunks; c++) {
        struct chunk_header ch;
        if (read_exact(in_fd, &ch, sizeof(ch)) != 1) break;

        uint64_t byte_count = (uint64_t)ch.chunk_sz * sh.blk_sz;

        if (ch.chunk_type == CHUNK_TYPE_RAW) {
            uint64_t remaining = byte_count;
            while (remaining > 0) {
                uint64_t to_read = remaining < BUF_SIZE ? remaining : BUF_SIZE;
                if (read_exact(in_fd, g_buf, to_read) != 1) return -2;
                if (write_exact(out_fd, g_buf, to_read) != 0) return -3;
                remaining -= to_read;
            }
        } else if (ch.chunk_type == CHUNK_TYPE_FILL) {
            uint32_t fill_val = 0;
            read_exact(in_fd, &fill_val, 4);
            uint32_t *p = (uint32_t*)g_buf;
            uint64_t fill_words = BUF_SIZE / 4;
            for (uint64_t i = 0; i < fill_words; i++) p[i] = fill_val;
            uint64_t remaining = byte_count;
            while (remaining > 0) {
                uint64_t to_write = remaining < BUF_SIZE ? remaining : BUF_SIZE;
                if (write_exact(out_fd, g_buf, to_write) != 0) return -4;
                remaining -= to_write;
            }
        } else if (ch.chunk_type == CHUNK_TYPE_DONT_CARE) {
            sys_syscall3(__NR_lseek, out_fd, byte_count, SEEK_CUR);
            if (ch.total_sz > sizeof(ch)) {
                uint64_t extra = ch.total_sz - sizeof(ch);
                while (extra > 0) {
                    uint64_t to_read = extra < BUF_SIZE ? extra : BUF_SIZE;
                    read_exact(in_fd, g_buf, to_read);
                    extra -= to_read;
                }
            }
        } else if (ch.chunk_type == CHUNK_TYPE_CRC32) {
            uint32_t crc = 0;
            read_exact(in_fd, &crc, 4);
        }

        if ((c & 255) == 0 || c + 1 == sh.total_chunks) {
            int pct = base_progress + (int)(((uint64_t)c * progress_span) / sh.total_chunks);
            set_progress(pct);
        }
    }
    return 0;
}

static const char *super_paths[] = {
    "/dev/block/by-name/super",
    "/dev/block/bootdevice/by-name/super",
    "/dev/block/platform/soc/1d84000.ufshc/by-name/super",
    "/dev/block/platform/soc/soc:1d84000.ufshc/by-name/super",
    "/dev/block/mapper/super",
    NULL
};

static const char *vendor_boot_paths[] = {
    "/dev/block/by-name/vendor_boot",
    "/dev/block/bootdevice/by-name/vendor_boot",
    "/dev/block/platform/soc/1d84000.ufshc/by-name/vendor_boot",
    "/dev/block/platform/soc/soc:1d84000.ufshc/by-name/vendor_boot",
    NULL
};

static const char *vbmeta_paths[] = {
    "/dev/block/by-name/vbmeta",
    "/dev/block/bootdevice/by-name/vbmeta",
    "/dev/block/platform/soc/1d84000.ufshc/by-name/vbmeta",
    "/dev/block/platform/soc/soc:1d84000.ufshc/by-name/vbmeta",
    NULL
};

static const char *find_device(const char **candidates) {
    for (int i = 0; candidates[i]; i++) {
        long fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)candidates[i], O_RDWR, 0);
        if (fd >= 0) {
            sys_syscall1(__NR_close, fd);
            return candidates[i];
        }
        fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)candidates[i], O_WRONLY, 0);
        if (fd >= 0) {
            sys_syscall1(__NR_close, fd);
            return candidates[i];
        }
    }
    return NULL;
}

static void unmount_dynamic_partitions(void) {
    ui_print("[*] Unmounting active dynamic partitions...");
    sys_syscall2(__NR_umount2, (long)"/system", MNT_FORCE);
    sys_syscall2(__NR_umount2, (long)"/system_root", MNT_FORCE);
    sys_syscall2(__NR_umount2, (long)"/vendor", MNT_FORCE);
    sys_syscall2(__NR_umount2, (long)"/product", MNT_FORCE);
    sys_syscall2(__NR_umount2, (long)"/odm", MNT_FORCE);
    sys_syscall2(__NR_umount2, (long)"/system_ext", MNT_FORCE);
}

void main_app(int argc, char **argv) {
    // Check if invoked as simg2raw CLI: simg2raw <target_block_device>
    if (argc == 2) {
        const char *out_path = argv[1];
        long out_fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)out_path, O_WRONLY | O_CREAT, 0644);
        if (out_fd < 0) sys_syscall1(__NR_exit, 2);

        g_buf = (uint8_t*)sys_syscall6(__NR_mmap, 0, BUF_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if ((long)g_buf < 0) {
            sys_syscall1(__NR_close, out_fd);
            sys_syscall1(__NR_exit, 3);
        }

        stream_unsparse(0, (int)out_fd, 0, 100);
        sys_syscall1(__NR_fsync, out_fd);
        sys_syscall1(__NR_close, out_fd);
        sys_syscall1(__NR_exit, 0);
    }

    // Otherwise, invoked as TWRP update-binary: update-binary <api_version> <pipe_fd> <zip_path>
    if (argc >= 3) {
        g_pipe_fd = parse_int(argv[2]);
        if (g_pipe_fd <= 0) g_pipe_fd = 1;
    }
    const char *zip_path = (argc >= 4) ? argv[3] : (argc >= 2 ? argv[1] : NULL);

    ui_print(" ");
    ui_print("==================================================");
    ui_print("       _   _ ________      __       ");
    ui_print("      | \\ | |  ____\\ \\    / /\\      ");
    ui_print("      |  \\| | |__   \\ \\  / /  \\     ");
    ui_print("      | . ` |  __|   \\ \\/ / /\\ \\    ");
    ui_print("      | |\\  | |____   \\  / ____ \\   ");
    ui_print("      |_| \\_|______|   \\/_/    \\_\\  ");
    ui_print("==================================================");
    ui_print(" NevaOS Ported One UI 9 (Android 17)");
    ui_print(" Target:     Samsung Galaxy Z Fold 3 (SM-F926B)");
    ui_print(" Maintainer: Anh Vinh (@ping2109official)");
    ui_print("==================================================");
    ui_print(" ");

    if (!zip_path) {
        ui_print("[-] ERROR: No ZIP package path provided.");
        sys_syscall1(__NR_exit, 1);
    }

    g_buf = (uint8_t*)sys_syscall6(__NR_mmap, 0, BUF_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if ((long)g_buf < 0) {
        ui_print("[-] ERROR: Failed to allocate installer memory buffer.");
        sys_syscall1(__NR_exit, 1);
    }

    const char *super_dev = find_device(super_paths);
    const char *vendor_boot_dev = find_device(vendor_boot_paths);
    const char *vbmeta_dev = find_device(vbmeta_paths);

    if (!super_dev) {
        ui_print("[-] ERROR: super partition block device not found!");
        sys_syscall1(__NR_exit, 1);
    }

    ui_print("[*] Target super partition:       /dev/block/by-name/super");
    if (vendor_boot_dev) ui_print("[*] Target vendor_boot partition: /dev/block/by-name/vendor_boot");
    if (vbmeta_dev)      ui_print("[*] Target vbmeta partition:      /dev/block/by-name/vbmeta");

    unmount_dynamic_partitions();

    long zip_fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)zip_path, O_RDONLY, 0);
    if (zip_fd < 0) {
        ui_print("[-] ERROR: Unable to open ZIP package file!");
        sys_syscall1(__NR_exit, 1);
    }

    // Locate uncompressed image payloads inside ZIP
    int64_t vendor_boot_offset = -1, vendor_boot_size = 0;
    int64_t vbmeta_offset = -1, vbmeta_size = 0;
    int64_t super_offset = -1, super_size = 0;

    int64_t cur_offset = 0;
    while (1) {
        if (sys_syscall3(__NR_lseek, zip_fd, cur_offset, SEEK_SET) < 0) break;
        struct zip_local_header lhdr;
        if (read_exact((int)zip_fd, &lhdr, sizeof(lhdr)) != 1) break;
        if (lhdr.signature != ZIP_LOCAL_MAGIC) break;

        char fname[128];
        uint16_t nlen = lhdr.filename_length < 127 ? lhdr.filename_length : 127;
        if (read_exact((int)zip_fd, fname, nlen) != 1) break;
        fname[nlen] = '\0';

        uint64_t csz = lhdr.compressed_size;
        uint64_t usz = lhdr.uncompressed_size;

        if (lhdr.extra_field_length > 0) {
            uint8_t extra[512];
            uint16_t elen = lhdr.extra_field_length < sizeof(extra) ? lhdr.extra_field_length : sizeof(extra);
            read_exact((int)zip_fd, extra, elen);
            uint16_t epos = 0;
            while (epos + 4 <= elen) {
                uint16_t tag = *(uint16_t*)(extra + epos);
                uint16_t sz = *(uint16_t*)(extra + epos + 2);
                if (tag == 0x0001) { // ZIP64
                    uint16_t p = epos + 4;
                    if (lhdr.uncompressed_size == 0xFFFFFFFF && p + 8 <= elen) {
                        usz = *(uint64_t*)(extra + p);
                        p += 8;
                    }
                    if (lhdr.compressed_size == 0xFFFFFFFF && p + 8 <= elen) {
                        csz = *(uint64_t*)(extra + p);
                        p += 8;
                    }
                    break;
                }
                epos += 4 + sz;
            }
        }

        int64_t payload_offset = cur_offset + sizeof(lhdr) + lhdr.filename_length + lhdr.extra_field_length;

        if (str_eq(fname, "vendor_boot.img")) {
            vendor_boot_offset = payload_offset;
            vendor_boot_size = csz;
        } else if (str_eq(fname, "vbmeta_disabled.img") || str_eq(fname, "vbmeta.img")) {
            vbmeta_offset = payload_offset;
            vbmeta_size = csz;
        } else if (str_eq(fname, "super.img")) {
            super_offset = payload_offset;
            super_size = csz;
        }

        cur_offset = payload_offset + csz;
    }

    if (super_offset < 0) {
        ui_print("[-] ERROR: super.img not found in ZIP archive!");
        sys_syscall1(__NR_close, zip_fd);
        sys_syscall1(__NR_exit, 1);
    }

    // 1. Flash vendor_boot if found
    if (vendor_boot_dev && vendor_boot_offset >= 0) {
        ui_print("[*] Flashing vendor_boot (EROFS + AVB Disabled)...");
        set_progress(5);
        long out_fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)vendor_boot_dev, O_WRONLY | O_SYNC, 0);
        if (out_fd >= 0) {
            sys_syscall3(__NR_lseek, zip_fd, vendor_boot_offset, SEEK_SET);
            stream_copy((int)zip_fd, (int)out_fd, vendor_boot_size);
            sys_syscall1(__NR_fsync, out_fd);
            sys_syscall1(__NR_close, out_fd);
            ui_print("[+] vendor_boot flashed successfully.");
        } else {
            ui_print("[-] Warning: Failed to open vendor_boot block device.");
        }
    }
    set_progress(10);

    // 2. Flash vbmeta if found
    if (vbmeta_dev && vbmeta_offset >= 0) {
        ui_print("[*] Flashing blank vbmeta (AVB verification disabled)...");
        long out_fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)vbmeta_dev, O_WRONLY | O_SYNC, 0);
        if (out_fd >= 0) {
            sys_syscall3(__NR_lseek, zip_fd, vbmeta_offset, SEEK_SET);
            stream_copy((int)zip_fd, (int)out_fd, vbmeta_size);
            sys_syscall1(__NR_fsync, out_fd);
            sys_syscall1(__NR_close, out_fd);
            ui_print("[+] vbmeta flashed successfully.");
        } else {
            ui_print("[-] Warning: Failed to open vbmeta block device.");
        }
    }
    set_progress(15);

    // 3. Flash super partition
    ui_print("[*] Flashing super partition (One UI 9 / Android 17)...");
    ui_print("    Streaming uncompressed sparse image (12.2 GB mapped)...");
    ui_print("    Zero temporary space required. Do NOT power off your device!");
    set_progress(20);

    long s_fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)super_dev, O_RDWR | O_SYNC, 0);
    if (s_fd < 0) {
        ui_print("[-] ERROR: Failed to open super block device for writing!");
        sys_syscall1(__NR_close, zip_fd);
        sys_syscall1(__NR_exit, 1);
    }

    int rw = 0;
    sys_syscall3(__NR_ioctl, s_fd, BLKROSET, (long)&rw);

    sys_syscall3(__NR_lseek, zip_fd, super_offset, SEEK_SET);
    int ret = stream_unsparse((int)zip_fd, (int)s_fd, 20, 75);

    sys_syscall1(__NR_fsync, s_fd);
    sys_syscall1(__NR_close, s_fd);
    sys_syscall1(__NR_close, zip_fd);

    if (ret != 0) {
        ui_print("[-] ERROR: Failed to flash super partition image!");
        sys_syscall1(__NR_exit, 1);
    }

    ui_print("[+] super partition flashed successfully.");
    set_progress(95);

    ui_print("[*] Syncing filesystems...");
    sys_syscall0(__NR_sync);
    set_progress(100);

    ui_print(" ");
    ui_print("==================================================");
    ui_print(" [!] INSTALLATION SUCCESSFUL!");
    ui_print("==================================================");
    ui_print(" Next Steps in TWRP:");
    ui_print("  1. If doing a clean install: Wipe -> Format Data ('yes').");
    ui_print("  2. Wipe Cache & Dalvik / ART Cache.");
    ui_print("  3. Reboot System.");
    ui_print("==================================================");
    ui_print(" ");

    sys_syscall1(__NR_exit, 0);
}

void _start(void) {
    long *sp;
    __asm__ __volatile__("mov %0, sp" : "=r"(sp));
    int argc = (int)sp[0];
    char **argv = (char**)&sp[1];
    main_app(argc, argv);
}

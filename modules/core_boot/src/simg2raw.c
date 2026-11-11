// simg2raw.c - Stream Android sparse or raw image from stdin to target block device
// Freestanding static Linux AArch64 executable
typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t;
typedef long int64_t;

#define NULL ((void*)0)

#define __NR_openat 56
#define __NR_close 57
#define __NR_lseek 62
#define __NR_read 63
#define __NR_write 64
#define __NR_fsync 82
#define __NR_exit 93
#define __NR_mmap 222

#define AT_FDCWD -100
#define O_WRONLY 01
#define O_CREAT  0100
#define SEEK_CUR 1

#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 0x02
#define MAP_ANONYMOUS 0x20

#define SPARSE_HEADER_MAGIC 0xed26ff3a
#define CHUNK_TYPE_RAW       0xcac1
#define CHUNK_TYPE_FILL      0xcac2
#define CHUNK_TYPE_DONT_CARE 0xcac3
#define CHUNK_TYPE_CRC32     0xcac4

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

static inline long sys_syscall1(long n, long a1) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a1;
    __asm__ __volatile__("svc #0" : "=r"(x0) : "r"(x8), "0"(x0) : "memory");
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

#define BUF_SIZE (1024 * 1024)

void real_start(int argc, char **argv) {
    if (argc < 2) {
        sys_syscall1(__NR_exit, 1);
    }
    const char *out_path = argv[1];
    long out_fd = sys_syscall4(__NR_openat, AT_FDCWD, (long)out_path, O_WRONLY | O_CREAT, 0644);
    if (out_fd < 0) {
        sys_syscall1(__NR_exit, 2);
    }

    uint8_t *buf = (uint8_t*)sys_syscall6(__NR_mmap, 0, BUF_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if ((long)buf < 0) {
        sys_syscall1(__NR_close, out_fd);
        sys_syscall1(__NR_exit, 3);
    }

    struct sparse_header sh;
    if (read_exact(0, &sh, sizeof(sh)) != 1) {
        sys_syscall1(__NR_close, out_fd);
        sys_syscall1(__NR_exit, 0);
    }

    if (sh.magic != SPARSE_HEADER_MAGIC) {
        // Raw image: stream stdin directly to out_fd
        write_exact((int)out_fd, &sh, sizeof(sh));
        while (1) {
            long n = sys_syscall3(__NR_read, 0, (long)buf, BUF_SIZE);
            if (n <= 0) break;
            write_exact((int)out_fd, buf, n);
        }
        sys_syscall1(__NR_fsync, out_fd);
        sys_syscall1(__NR_close, out_fd);
        sys_syscall1(__NR_exit, 0);
    }

    if (sh.file_hdr_sz > sizeof(sh)) {
        uint64_t extra = sh.file_hdr_sz - sizeof(sh);
        while (extra > 0) {
            uint64_t to_read = extra < BUF_SIZE ? extra : BUF_SIZE;
            read_exact(0, buf, to_read);
            extra -= to_read;
        }
    }

    for (uint32_t c = 0; c < sh.total_chunks; c++) {
        struct chunk_header ch;
        if (read_exact(0, &ch, sizeof(ch)) != 1) {
            break;
        }
        uint64_t byte_count = (uint64_t)ch.chunk_sz * sh.blk_sz;

        if (ch.chunk_type == CHUNK_TYPE_RAW) {
            uint64_t remaining = byte_count;
            while (remaining > 0) {
                uint64_t to_read = remaining < BUF_SIZE ? remaining : BUF_SIZE;
                if (read_exact(0, buf, to_read) != 1) {
                    sys_syscall1(__NR_close, out_fd);
                    sys_syscall1(__NR_exit, 4);
                }
                write_exact((int)out_fd, buf, to_read);
                remaining -= to_read;
            }
        } else if (ch.chunk_type == CHUNK_TYPE_FILL) {
            uint32_t fill_val = 0;
            read_exact(0, &fill_val, 4);
            uint32_t *p = (uint32_t*)buf;
            uint64_t fill_words = BUF_SIZE / 4;
            for (uint64_t i = 0; i < fill_words; i++) p[i] = fill_val;
            uint64_t remaining = byte_count;
            while (remaining > 0) {
                uint64_t to_write = remaining < BUF_SIZE ? remaining : BUF_SIZE;
                write_exact((int)out_fd, buf, to_write);
                remaining -= to_write;
            }
        } else if (ch.chunk_type == CHUNK_TYPE_DONT_CARE) {
            sys_syscall3(__NR_lseek, out_fd, byte_count, SEEK_CUR);
            if (ch.total_sz > sizeof(ch)) {
                uint64_t extra = ch.total_sz - sizeof(ch);
                while (extra > 0) {
                    uint64_t to_read = extra < BUF_SIZE ? extra : BUF_SIZE;
                    read_exact(0, buf, to_read);
                    extra -= to_read;
                }
            }
        } else if (ch.chunk_type == CHUNK_TYPE_CRC32) {
            uint32_t crc = 0;
            read_exact(0, &crc, 4);
        }
    }

    sys_syscall1(__NR_fsync, out_fd);
    sys_syscall1(__NR_close, out_fd);
    sys_syscall1(__NR_exit, 0);
}

__asm__(
    ".text\n"
    ".globl _start\n"
    ".type _start, @function\n"
    "_start:\n"
    "    ldr x0, [sp]\n"
    "    add x1, sp, #8\n"
    "    b .+4\n"
    ".size _start, . - _start\n"
);

// neva_netstatsd.c - Lightweight eBPF netstats feeder daemon for NevaOS
typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t;
typedef long int64_t;

#define NULL ((void*)0)

void* memcpy(void* d, const void* s, unsigned long n) {
    char* cd = (char*)d;
    const char* cs = (const char*)s;
    while (n--) *cd++ = *cs++;
    return d;
}

void* memset(void* s, int c, unsigned long n) {
    char* cs = (char*)s;
    while (n--) *cs++ = (char)c;
    return s;
}

#define __NR_ioctl 29
#define __NR_openat 56
#define __NR_close 57
#define __NR_read 63
#define __NR_exit 93
#define __NR_nanosleep 101
#define __NR_socket 198
#define __NR_bpf 280

#define AT_FDCWD -100
#define O_RDONLY 0
#define AF_INET 2
#define SOCK_DGRAM 2
#define SIOCGIFINDEX 0x8933

#define BPF_MAP_LOOKUP_ELEM 1
#define BPF_MAP_UPDATE_ELEM 2
#define BPF_OBJ_GET 7

struct bpf_obj_attr {
    uint64_t pathname;
    uint32_t bpf_fd;
    uint32_t file_flags;
};

struct bpf_map_attr {
    uint32_t map_fd;
    uint32_t pad;
    uint64_t key;
    uint64_t value;
    uint64_t flags;
};

struct StatsKey {
    uint32_t uid;
    uint32_t tag;
    uint32_t counterSet;
    uint32_t ifaceIndex;
};

struct StatsValue {
    uint64_t rxPackets;
    uint64_t rxBytes;
    uint64_t txPackets;
    uint64_t txBytes;
};

struct TetherStatsValue {
    uint64_t rxPackets;
    uint64_t rxBytes;
    uint64_t rxErrors;
    uint64_t txPackets;
    uint64_t txBytes;
    uint64_t txErrors;
};

struct timespec {
    int64_t tv_sec;
    int64_t tv_nsec;
};

struct ifreq {
    char ifr_name[16];
    union {
        int ifr_ifindex;
    } ifru;
};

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

static int bpf_obj_get(const char* path) {
    struct bpf_obj_attr attr;
    memset(&attr, 0, sizeof(attr));
    attr.pathname = (uint64_t)path;
    return (int)sys_syscall3(__NR_bpf, BPF_OBJ_GET, (long)&attr, sizeof(attr));
}

static int bpf_map_update(int fd, const void* key, const void* value) {
    struct bpf_map_attr attr;
    memset(&attr, 0, sizeof(attr));
    attr.map_fd = (uint32_t)fd;
    attr.key = (uint64_t)key;
    attr.value = (uint64_t)value;
    attr.flags = 0;
    return (int)sys_syscall3(__NR_bpf, BPF_MAP_UPDATE_ELEM, (long)&attr, sizeof(attr));
}

static int bpf_map_lookup(int fd, const void* key, void* value) {
    struct bpf_map_attr attr;
    memset(&attr, 0, sizeof(attr));
    attr.map_fd = (uint32_t)fd;
    attr.key = (uint64_t)key;
    attr.value = (uint64_t)value;
    return (int)sys_syscall3(__NR_bpf, BPF_MAP_LOOKUP_ELEM, (long)&attr, sizeof(attr));
}

static uint64_t parse_u64(const char** p) {
    while (**p == ' ' || **p == '\t') (*p)++;
    uint64_t v = 0;
    while (**p >= '0' && **p <= '9') {
        v = v * 10 + (**p - '0');
        (*p)++;
    }
    return v;
}

struct IfaceTrack {
    char name[16];
    uint32_t ifindex;
    uint64_t last_rx;
    uint64_t last_tx;
};

#define MAX_TRACK_IFACES 32
static struct IfaceTrack g_tracks[MAX_TRACK_IFACES];

void _start(void) {
    int fd_iface_map = -1;
    int fd_idx_map = -1;
    int fd_stats_a = -1;
    int fd_stats_b = -1;
    int fd_app_stats = -1;
    int fd_tether_stats = -1;
    int fd_mbb_total = -1;
    int sock_fd = -1;

    struct timespec wait_ts;
    wait_ts.tv_sec = 1;
    wait_ts.tv_nsec = 0;

    while (1) {
        fd_iface_map = bpf_obj_get("/sys/fs/bpf/netd_shared/map_netd_iface_stats_map");
        if (fd_iface_map >= 0) break;
        sys_syscall2(__NR_nanosleep, (long)&wait_ts, 0);
    }

    fd_idx_map = bpf_obj_get("/sys/fs/bpf/netd_shared/map_netd_iface_index_name_map");
    fd_stats_a = bpf_obj_get("/sys/fs/bpf/netd_shared/map_netd_stats_map_A");
    fd_stats_b = bpf_obj_get("/sys/fs/bpf/netd_shared/map_netd_stats_map_B");
    fd_app_stats = bpf_obj_get("/sys/fs/bpf/netd_shared/map_netd_app_uid_stats_map");
    fd_tether_stats = bpf_obj_get("/sys/fs/bpf/tethering/map_offload_tether_stats_map");
    fd_mbb_total = bpf_obj_get("/sys/fs/bpf/netd_shared/map_semSmartHS_mbb_mac_total_map");

    sock_fd = (int)sys_syscall3(__NR_socket, AF_INET, SOCK_DGRAM, 0);

    struct timespec sleep_ts;
    sleep_ts.tv_sec = 2;
    sleep_ts.tv_nsec = 0;

    char buf[4096];

    while (1) {
        int proc_fd = (int)sys_syscall4(__NR_openat, AT_FDCWD, (long)"/proc/net/dev", O_RDONLY, 0);
        if (proc_fd >= 0) {
            long nread = sys_syscall3(__NR_read, proc_fd, (long)buf, sizeof(buf) - 1);
            sys_syscall1(__NR_close, proc_fd);

            if (nread > 0) {
                buf[nread] = '\0';
                const char* cur = buf;

                while (*cur) {
                    const char* line_start = cur;
                    while (*cur && *cur != '\n') cur++;
                    const char* line_end = cur;
                    if (*cur == '\n') cur++;

                    const char* colon = line_start;
                    while (colon < line_end && *colon != ':') colon++;
                    if (colon >= line_end) continue;

                    const char* name_p = line_start;
                    while (name_p < colon && (*name_p == ' ' || *name_p == '\t')) name_p++;
                    int name_len = (int)(colon - name_p);
                    if (name_len <= 0 || name_len >= 16) continue;

                    char ifname[16];
                    memset(ifname, 0, sizeof(ifname));
                    memcpy(ifname, name_p, name_len);

                    if (ifname[0] == 'l' && ifname[1] == 'o' && ifname[2] == '\0') continue;

                    const char* p = colon + 1;
                    uint64_t rx_bytes = parse_u64(&p);
                    uint64_t rx_packets = parse_u64(&p);
                    for (int k = 0; k < 6; k++) parse_u64(&p);
                    uint64_t tx_bytes = parse_u64(&p);
                    uint64_t tx_packets = parse_u64(&p);

                    struct ifreq ifr;
                    memset(&ifr, 0, sizeof(ifr));
                    memcpy(ifr.ifr_name, ifname, name_len);
                    uint32_t ifindex = 0;
                    if (sock_fd >= 0 && sys_syscall3(__NR_ioctl, sock_fd, SIOCGIFINDEX, (long)&ifr) >= 0) {
                        ifindex = (uint32_t)ifr.ifru.ifr_ifindex;
                    }

                    if (ifindex > 0) {
                        if (fd_idx_map >= 0) {
                            bpf_map_update(fd_idx_map, &ifindex, ifname);
                        }

                        if (fd_iface_map >= 0) {
                            struct StatsValue val;
                            val.rxPackets = rx_packets;
                            val.rxBytes = rx_bytes;
                            val.txPackets = tx_packets;
                            val.txBytes = tx_bytes;
                            bpf_map_update(fd_iface_map, &ifindex, &val);
                        }

                        int t_idx = -1;
                        for (int i = 0; i < MAX_TRACK_IFACES; i++) {
                            if (g_tracks[i].ifindex == ifindex) {
                                t_idx = i;
                                break;
                            }
                            if (t_idx == -1 && g_tracks[i].ifindex == 0) {
                                t_idx = i;
                            }
                        }

                        if (t_idx >= 0) {
                            if (g_tracks[t_idx].ifindex == 0) {
                                g_tracks[t_idx].ifindex = ifindex;
                                memcpy(g_tracks[t_idx].name, ifname, 16);
                                g_tracks[t_idx].last_rx = rx_bytes;
                                g_tracks[t_idx].last_tx = tx_bytes;
                            } else {
                                uint64_t d_rx = (rx_bytes >= g_tracks[t_idx].last_rx) ? (rx_bytes - g_tracks[t_idx].last_rx) : rx_bytes;
                                uint64_t d_tx = (tx_bytes >= g_tracks[t_idx].last_tx) ? (tx_bytes - g_tracks[t_idx].last_tx) : tx_bytes;
                                g_tracks[t_idx].last_rx = rx_bytes;
                                g_tracks[t_idx].last_tx = tx_bytes;

                                if (d_rx > 0 || d_tx > 0) {
                                    int is_hotspot = (ifname[0] == 's' && ifname[1] == 'w' && ifname[2] == 'l') ||
                                                     (ifname[0] == 'a' && ifname[1] == 'p');
                                    uint32_t target_uid = is_hotspot ? 1073 : 1000;

                                    struct StatsKey key;
                                    key.uid = target_uid;
                                    key.tag = 0;
                                    key.counterSet = 0;
                                    key.ifaceIndex = ifindex;

                                    for (int m = 0; m < 2; m++) {
                                        int m_fd = (m == 0) ? fd_stats_a : fd_stats_b;
                                        if (m_fd >= 0) {
                                            struct StatsValue s_val;
                                            memset(&s_val, 0, sizeof(s_val));
                                            bpf_map_lookup(m_fd, &key, &s_val);
                                            s_val.rxBytes += d_rx;
                                            s_val.txBytes += d_tx;
                                            s_val.rxPackets += (d_rx > 0) ? 1 : 0;
                                            s_val.txPackets += (d_tx > 0) ? 1 : 0;
                                            bpf_map_update(m_fd, &key, &s_val);
                                        }
                                    }

                                    if (fd_app_stats >= 0) {
                                        struct StatsValue a_val;
                                        memset(&a_val, 0, sizeof(a_val));
                                        bpf_map_lookup(fd_app_stats, &target_uid, &a_val);
                                        a_val.rxBytes += d_rx;
                                        a_val.txBytes += d_tx;
                                        a_val.rxPackets += (d_rx > 0) ? 1 : 0;
                                        a_val.txPackets += (d_tx > 0) ? 1 : 0;
                                        bpf_map_update(fd_app_stats, &target_uid, &a_val);
                                    }

                                    if (is_hotspot) {
                                        if (fd_tether_stats >= 0) {
                                            struct TetherStatsValue t_val;
                                            memset(&t_val, 0, sizeof(t_val));
                                            bpf_map_lookup(fd_tether_stats, &ifindex, &t_val);
                                            t_val.rxBytes += d_rx;
                                            t_val.txBytes += d_tx;
                                            t_val.rxPackets += (d_rx > 0) ? 1 : 0;
                                            t_val.txPackets += (d_tx > 0) ? 1 : 0;
                                            bpf_map_update(fd_tether_stats, &ifindex, &t_val);
                                        }
                                        if (fd_mbb_total >= 0) {
                                            uint32_t mbb_key = 0;
                                            uint64_t total_bytes = rx_bytes + tx_bytes;
                                            bpf_map_update(fd_mbb_total, &mbb_key, &total_bytes);
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        sys_syscall2(__NR_nanosleep, (long)&sleep_ts, 0);
    }
}

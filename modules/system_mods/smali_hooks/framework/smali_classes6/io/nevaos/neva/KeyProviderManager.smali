.class public final Lio/nevaos/neva/KeyProviderManager;
.super Ljava/lang/Object;
.source "KeyProviderManager.java"


# annotations
.annotation system Ldalvik/annotation/MemberClasses;
    value = {
        Lio/nevaos/neva/KeyProviderManager$DefaultKeyboxProvider;
    }
.end annotation


# static fields
.field private static final blacklist DEBUG:Z = false

.field private static final blacklist TAG:Ljava/lang/String; = "KeyProviderManager"

.field private static volatile blacklist sInstance:Lio/nevaos/neva/IKeyboxProvider;


# direct methods
.method static bridge synthetic blacklist -$$Nest$smdlog(Ljava/lang/String;)V
    .locals 0

    invoke-static {p0}, Lio/nevaos/neva/KeyProviderManager;->dlog(Ljava/lang/String;)V

    return-void
.end method

.method private constructor blacklist <init>()V
    .locals 0

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method

.method private static blacklist dlog(Ljava/lang/String;)V
    .locals 0

    return-void
.end method

.method public static blacklist getProvider()Lio/nevaos/neva/IKeyboxProvider;
    .locals 3

    sget-object v0, Lio/nevaos/neva/KeyProviderManager;->sInstance:Lio/nevaos/neva/IKeyboxProvider;

    if-nez v0, :cond_1

    const-class v1, Lio/nevaos/neva/KeyProviderManager;

    monitor-enter v1

    :try_start_0
    sget-object v0, Lio/nevaos/neva/KeyProviderManager;->sInstance:Lio/nevaos/neva/IKeyboxProvider;

    if-nez v0, :cond_0

    new-instance v0, Lio/nevaos/neva/KeyProviderManager$DefaultKeyboxProvider;

    const/4 v2, 0x0

    invoke-direct {v0, v2}, Lio/nevaos/neva/KeyProviderManager$DefaultKeyboxProvider;-><init>(Lio/nevaos/neva/KeyProviderManager-IA;)V

    sput-object v0, Lio/nevaos/neva/KeyProviderManager;->sInstance:Lio/nevaos/neva/IKeyboxProvider;

    :cond_0
    monitor-exit v1

    return-object v0

    :catchall_0
    move-exception v0

    monitor-exit v1
    :try_end_0
    .catchall {:try_start_0 .. :try_end_0} :catchall_0

    throw v0

    :cond_1
    return-object v0
.end method

.method public static blacklist isKeyboxAvailable()Z
    .locals 2

    const-string v0, "persist.sys.neva.keybox"

    const/4 v1, 0x0

    invoke-static {v0, v1}, Landroid/os/SemSystemProperties;->getBoolean(Ljava/lang/String;Z)Z

    move-result v0

    if-nez v0, :cond_0

    return v1

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->getProvider()Lio/nevaos/neva/IKeyboxProvider;

    move-result-object v0

    invoke-interface {v0}, Lio/nevaos/neva/IKeyboxProvider;->hasKeybox()Z

    move-result v0

    return v0
.end method
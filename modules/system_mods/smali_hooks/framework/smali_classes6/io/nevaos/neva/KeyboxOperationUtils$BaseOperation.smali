.class Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;
.super Landroid/system/keystore2/IKeystoreOperation$Default;
.source "KeyboxOperationUtils.java"


# annotations
.annotation system Ldalvik/annotation/EnclosingClass;
    value = Lio/nevaos/neva/KeyboxOperationUtils;
.end annotation

.annotation system Ldalvik/annotation/InnerClass;
    accessFlags = 0x8
    name = "BaseOperation"
.end annotation


# instance fields
.field private final blacklist keyId:J

.field private blacklist pruned:Z


# direct methods
.method constructor blacklist <init>(J)V
    .locals 1

    invoke-direct {p0}, Landroid/system/keystore2/IKeystoreOperation$Default;-><init>()V

    const/4 v0, 0x0

    iput-boolean v0, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->pruned:Z

    iput-wide p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->keyId:J

    return-void
.end method


# virtual methods
.method public blacklist abort()V
    .locals 0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->unregisterOperation(Landroid/system/keystore2/IKeystoreOperation;)V

    return-void
.end method

.method protected blacklist checkInputLength([B)V
    .locals 0

    if-eqz p1, :cond_1

    array-length p0, p1

    const p1, 0x8000

    if-gt p0, p1, :cond_0

    goto :goto_0

    :cond_0
    new-instance p0, Landroid/os/ServiceSpecificException;

    const/16 p1, 0x15

    invoke-direct {p0, p1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw p0

    :cond_1
    :goto_0
    return-void
.end method

.method protected blacklist checkOperationLifecycle()V
    .locals 1

    iget-boolean p0, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->pruned:Z

    if-nez p0, :cond_0

    return-void

    :cond_0
    new-instance p0, Landroid/os/ServiceSpecificException;

    const/16 v0, -0x1c

    invoke-direct {p0, v0}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw p0
.end method

.method public blacklist getInterfaceHash()Ljava/lang/String;
    .locals 0

    const-string p0, "98d815116c190250e9e5a1d9182cea8126fd0e97"

    return-object p0
.end method

.method public blacklist getInterfaceVersion()I
    .locals 0

    const/4 p0, 0x5

    return p0
.end method

.method blacklist prune()V
    .locals 1

    const/4 v0, 0x1

    iput-boolean v0, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->pruned:Z

    return-void
.end method

.method public blacklist updateAad([B)V
    .locals 0

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->checkOperationLifecycle()V

    invoke-virtual {p0, p1}, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->checkInputLength([B)V

    new-instance p0, Landroid/os/ServiceSpecificException;

    const/16 p1, -0x28

    invoke-direct {p0, p1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw p0
.end method

.method protected blacklist updateKeyMaxUsageCount()V
    .locals 4

    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v0

    if-nez v0, :cond_0

    goto :goto_0

    :cond_0
    iget-wide v1, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->keyId:J

    invoke-virtual {v0, v1, v2}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyData(J)Landroid/util/Pair;

    move-result-object v1

    if-nez v1, :cond_1

    goto :goto_0

    :cond_1
    iget-object v1, v1, Landroid/util/Pair;->second:Ljava/lang/Object;

    check-cast v1, Landroid/system/keystore2/KeyMetadata;

    invoke-static {v1}, Lio/nevaos/neva/KeyboxUtils;->getKeyMaxUsageCount(Landroid/system/keystore2/KeyMetadata;)I

    move-result v1

    if-lez v1, :cond_2

    iget-wide v2, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->keyId:J

    add-int/lit8 v1, v1, -0x1

    invoke-virtual {v0, v2, v3, v1}, Lio/nevaos/neva/KeyboxDbHelper;->updateKeyMaxUsageCount(JI)V

    :cond_2
    if-nez v1, :cond_3

    iget-wide v1, p0, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;->keyId:J

    invoke-virtual {v0, v1, v2}, Lio/nevaos/neva/KeyboxDbHelper;->deleteKeyData(J)Z

    :cond_3
    :goto_0
    return-void
.end method
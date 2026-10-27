.class final Lio/nevaos/neva/KeyboxOperationUtils;
.super Ljava/lang/Object;
.source "KeyboxOperationUtils.java"


# annotations
.annotation system Ldalvik/annotation/MemberClasses;
    value = {
        Lio/nevaos/neva/KeyboxOperationUtils$DecryptOperation;,
        Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;,
        Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;,
        Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;
    }
.end annotation


# static fields
.field private static final blacklist DEBUG:Z = false

.field private static final blacklist TAG:Ljava/lang/String; = "KeyboxOperationUtils"


# direct methods
.method private constructor blacklist <init>()V
    .locals 0

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method

.method private static blacklist dlog(Ljava/lang/String;)V
    .locals 0

    return-void
.end method

.method static blacklist getDecryptOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;
    .locals 6
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Landroid/os/ServiceSpecificException;
        }
    .end annotation

    const/4 v4, 0x0

    const/4 v5, 0x0

    move-wide v0, p0

    move-object v2, p2

    move-object v3, p3

    invoke-static/range {v0 .. v5}, Lio/nevaos/neva/KeyboxOperationUtils;->getDecryptOperation(JLjava/security/PrivateKey;Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Integer;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object p0

    return-object p0
.end method

.method static blacklist getDecryptOperation(JLjava/security/PrivateKey;Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Integer;)Landroid/system/keystore2/CreateOperationResponse;
    .locals 8
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Landroid/os/ServiceSpecificException;
        }
    .end annotation

    new-instance v0, Landroid/system/keystore2/CreateOperationResponse;

    invoke-direct {v0}, Landroid/system/keystore2/CreateOperationResponse;-><init>()V

    new-instance v1, Lio/nevaos/neva/KeyboxOperationUtils$DecryptOperation;

    move-wide v2, p0

    move-object v4, p2

    move-object v5, p3

    move-object v6, p4

    move-object v7, p5

    invoke-direct/range {v1 .. v7}, Lio/nevaos/neva/KeyboxOperationUtils$DecryptOperation;-><init>(JLjava/security/PrivateKey;Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Integer;)V

    invoke-static {v1}, Lio/nevaos/neva/KeyboxUtils;->registerOperation(Landroid/system/keystore2/IKeystoreOperation;)Landroid/system/keystore2/IKeystoreOperation;

    move-result-object p0

    iput-object p0, v0, Landroid/system/keystore2/CreateOperationResponse;->iOperation:Landroid/system/keystore2/IKeystoreOperation;

    const-string p0, "Called createOperation with purpose DECRYPT"

    invoke-static {p0}, Lio/nevaos/neva/KeyboxOperationUtils;->dlog(Ljava/lang/String;)V

    return-object v0
.end method

.method static blacklist getKeyAgreementOperation(JLjava/security/PrivateKey;)Landroid/system/keystore2/CreateOperationResponse;
    .locals 2
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Landroid/os/ServiceSpecificException;
        }
    .end annotation

    new-instance v0, Landroid/system/keystore2/CreateOperationResponse;

    invoke-direct {v0}, Landroid/system/keystore2/CreateOperationResponse;-><init>()V

    new-instance v1, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;

    invoke-direct {v1, p0, p1, p2}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;-><init>(JLjava/security/PrivateKey;)V

    invoke-static {v1}, Lio/nevaos/neva/KeyboxUtils;->registerOperation(Landroid/system/keystore2/IKeystoreOperation;)Landroid/system/keystore2/IKeystoreOperation;

    move-result-object p0

    iput-object p0, v0, Landroid/system/keystore2/CreateOperationResponse;->iOperation:Landroid/system/keystore2/IKeystoreOperation;

    const-string p0, "Called createOperation with purpose AGREE_KEY"

    invoke-static {p0}, Lio/nevaos/neva/KeyboxOperationUtils;->dlog(Ljava/lang/String;)V

    return-object v0
.end method

.method static blacklist getSignOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;
    .locals 2
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Landroid/os/ServiceSpecificException;
        }
    .end annotation

    new-instance v0, Landroid/system/keystore2/CreateOperationResponse;

    invoke-direct {v0}, Landroid/system/keystore2/CreateOperationResponse;-><init>()V

    new-instance v1, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;

    invoke-direct {v1, p0, p1, p2, p3}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;-><init>(JLjava/security/PrivateKey;Ljava/lang/String;)V

    invoke-static {v1}, Lio/nevaos/neva/KeyboxUtils;->registerOperation(Landroid/system/keystore2/IKeystoreOperation;)Landroid/system/keystore2/IKeystoreOperation;

    move-result-object p0

    iput-object p0, v0, Landroid/system/keystore2/CreateOperationResponse;->iOperation:Landroid/system/keystore2/IKeystoreOperation;

    const-string p0, "Called createOperation with purpose SIGN"

    invoke-static {p0}, Lio/nevaos/neva/KeyboxOperationUtils;->dlog(Ljava/lang/String;)V

    return-object v0
.end method
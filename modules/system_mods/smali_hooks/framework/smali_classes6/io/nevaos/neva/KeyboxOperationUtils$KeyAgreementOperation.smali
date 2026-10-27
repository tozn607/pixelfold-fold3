.class final Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;
.super Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;
.source "KeyboxOperationUtils.java"


# annotations
.annotation system Ldalvik/annotation/EnclosingClass;
    value = Lio/nevaos/neva/KeyboxOperationUtils;
.end annotation

.annotation system Ldalvik/annotation/InnerClass;
    accessFlags = 0x1a
    name = "KeyAgreementOperation"
.end annotation


# instance fields
.field private final blacklist keyAgreement:Ljavax/crypto/KeyAgreement;

.field private final blacklist output:Ljava/io/ByteArrayOutputStream;


# direct methods
.method constructor blacklist <init>(JLjava/security/PrivateKey;)V
    .locals 0
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Landroid/os/ServiceSpecificException;
        }
    .end annotation

    invoke-direct {p0, p1, p2}, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;-><init>(J)V

    new-instance p1, Ljava/io/ByteArrayOutputStream;

    invoke-direct {p1}, Ljava/io/ByteArrayOutputStream;-><init>()V

    iput-object p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->output:Ljava/io/ByteArrayOutputStream;

    :try_start_0
    const-string p1, "ECDH"

    invoke-static {p1}, Ljavax/crypto/KeyAgreement;->getInstance(Ljava/lang/String;)Ljavax/crypto/KeyAgreement;

    move-result-object p1

    iput-object p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->keyAgreement:Ljavax/crypto/KeyAgreement;

    invoke-virtual {p1, p3}, Ljavax/crypto/KeyAgreement;->init(Ljava/security/Key;)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    return-void

    :catch_0
    move-exception p0

    new-instance p1, Landroid/os/ServiceSpecificException;

    const/16 p2, -0x3e8

    invoke-virtual {p0}, Ljava/lang/Exception;->getMessage()Ljava/lang/String;

    move-result-object p0

    invoke-direct {p1, p2, p0}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p1
.end method


# virtual methods
.method public blacklist finish([B[B)[B
    .locals 1

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->checkOperationLifecycle()V

    invoke-virtual {p0, p1}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->checkInputLength([B)V

    :try_start_0
    iget-object p2, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->output:Ljava/io/ByteArrayOutputStream;

    invoke-virtual {p2, p1}, Ljava/io/ByteArrayOutputStream;->write([B)V

    const-string p1, "EC"

    invoke-static {p1}, Ljava/security/KeyFactory;->getInstance(Ljava/lang/String;)Ljava/security/KeyFactory;

    move-result-object p1

    new-instance p2, Ljava/security/spec/X509EncodedKeySpec;

    iget-object v0, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->output:Ljava/io/ByteArrayOutputStream;

    invoke-virtual {v0}, Ljava/io/ByteArrayOutputStream;->toByteArray()[B

    move-result-object v0

    invoke-direct {p2, v0}, Ljava/security/spec/X509EncodedKeySpec;-><init>([B)V

    invoke-virtual {p1, p2}, Ljava/security/KeyFactory;->generatePublic(Ljava/security/spec/KeySpec;)Ljava/security/PublicKey;

    move-result-object p1

    iget-object p2, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->keyAgreement:Ljavax/crypto/KeyAgreement;

    const/4 v0, 0x1

    invoke-virtual {p2, p1, v0}, Ljavax/crypto/KeyAgreement;->doPhase(Ljava/security/Key;Z)Ljava/security/Key;

    iget-object p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->keyAgreement:Ljavax/crypto/KeyAgreement;

    invoke-virtual {p1}, Ljavax/crypto/KeyAgreement;->generateSecret()[B

    move-result-object p1
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    .catchall {:try_start_0 .. :try_end_0} :catchall_0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->unregisterOperation(Landroid/system/keystore2/IKeystoreOperation;)V

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->updateKeyMaxUsageCount()V

    return-object p1

    :catchall_0
    move-exception p1

    goto :goto_0

    :catch_0
    move-exception p1

    :try_start_1
    new-instance p2, Landroid/os/ServiceSpecificException;

    invoke-virtual {p1}, Ljava/lang/Exception;->getMessage()Ljava/lang/String;

    move-result-object p1

    const/16 v0, -0x3e8

    invoke-direct {p2, v0, p1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p2
    :try_end_1
    .catchall {:try_start_1 .. :try_end_1} :catchall_0

    :goto_0
    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->unregisterOperation(Landroid/system/keystore2/IKeystoreOperation;)V

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->updateKeyMaxUsageCount()V

    throw p1
.end method

.method public blacklist update([B)[B
    .locals 1

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->checkOperationLifecycle()V

    invoke-virtual {p0, p1}, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->checkInputLength([B)V

    :try_start_0
    iget-object p0, p0, Lio/nevaos/neva/KeyboxOperationUtils$KeyAgreementOperation;->output:Ljava/io/ByteArrayOutputStream;

    invoke-virtual {p0, p1}, Ljava/io/ByteArrayOutputStream;->write([B)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    const/4 p0, 0x0

    return-object p0

    :catch_0
    move-exception p0

    new-instance p1, Landroid/os/ServiceSpecificException;

    const/16 v0, -0x3e8

    invoke-virtual {p0}, Ljava/lang/Exception;->getMessage()Ljava/lang/String;

    move-result-object p0

    invoke-direct {p1, v0, p0}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p1
.end method
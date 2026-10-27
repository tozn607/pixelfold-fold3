.class final Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;
.super Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;
.source "KeyboxOperationUtils.java"


# annotations
.annotation system Ldalvik/annotation/EnclosingClass;
    value = Lio/nevaos/neva/KeyboxOperationUtils;
.end annotation

.annotation system Ldalvik/annotation/InnerClass;
    accessFlags = 0x1a
    name = "SignOperation"
.end annotation


# instance fields
.field private final blacklist cipher:Ljavax/crypto/Cipher;

.field private final blacklist signature:Ljava/security/Signature;


# direct methods
.method constructor blacklist <init>(JLjava/security/PrivateKey;Ljava/lang/String;)V
    .locals 0
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Landroid/os/ServiceSpecificException;
        }
    .end annotation

    invoke-direct {p0, p1, p2}, Lio/nevaos/neva/KeyboxOperationUtils$BaseOperation;-><init>(J)V

    :try_start_0
    const-string p1, "RSA/None/NoPadding"

    invoke-virtual {p1, p4}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result p1

    const/4 p2, 0x0

    if-eqz p1, :cond_0

    invoke-static {p4}, Ljavax/crypto/Cipher;->getInstance(Ljava/lang/String;)Ljavax/crypto/Cipher;

    move-result-object p1

    iput-object p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->cipher:Ljavax/crypto/Cipher;

    const/4 p4, 0x1

    invoke-virtual {p1, p4, p3}, Ljavax/crypto/Cipher;->init(ILjava/security/Key;)V

    iput-object p2, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->signature:Ljava/security/Signature;

    return-void

    :cond_0
    iput-object p2, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->cipher:Ljavax/crypto/Cipher;

    invoke-static {p4}, Ljava/security/Signature;->getInstance(Ljava/lang/String;)Ljava/security/Signature;

    move-result-object p1

    iput-object p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->signature:Ljava/security/Signature;

    invoke-virtual {p1, p3}, Ljava/security/Signature;->initSign(Ljava/security/PrivateKey;)V
    :try_end_0
    .catch Ljavax/crypto/NoSuchPaddingException; {:try_start_0 .. :try_end_0} :catch_1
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

    :catch_1
    move-exception p0

    new-instance p1, Landroid/os/ServiceSpecificException;

    const/16 p2, -0xa

    invoke-virtual {p0}, Ljavax/crypto/NoSuchPaddingException;->getMessage()Ljava/lang/String;

    move-result-object p0

    invoke-direct {p1, p2, p0}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p1
.end method


# virtual methods
.method public blacklist finish([B[B)[B
    .locals 1

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->checkOperationLifecycle()V

    invoke-virtual {p0, p1}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->checkInputLength([B)V

    :try_start_0
    iget-object p2, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->cipher:Ljavax/crypto/Cipher;

    if-eqz p2, :cond_1

    if-nez p1, :cond_0

    invoke-virtual {p2}, Ljavax/crypto/Cipher;->doFinal()[B

    move-result-object p1

    goto :goto_0

    :cond_0
    invoke-virtual {p2, p1}, Ljavax/crypto/Cipher;->doFinal([B)[B

    move-result-object p1

    goto :goto_0

    :cond_1
    iget-object p2, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->signature:Ljava/security/Signature;

    if-eqz p2, :cond_2

    invoke-virtual {p2, p1}, Ljava/security/Signature;->update([B)V

    iget-object p1, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->signature:Ljava/security/Signature;

    invoke-virtual {p1}, Ljava/security/Signature;->sign()[B

    move-result-object p1
    :try_end_0
    .catch Ljavax/crypto/BadPaddingException; {:try_start_0 .. :try_end_0} :catch_2
    .catch Ljavax/crypto/IllegalBlockSizeException; {:try_start_0 .. :try_end_0} :catch_1
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0
    .catchall {:try_start_0 .. :try_end_0} :catchall_0

    goto :goto_0

    :cond_2
    const/4 p1, 0x0

    :goto_0
    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->unregisterOperation(Landroid/system/keystore2/IKeystoreOperation;)V

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->updateKeyMaxUsageCount()V

    return-object p1

    :catchall_0
    move-exception p1

    goto :goto_1

    :catch_0
    move-exception p1

    :try_start_1
    new-instance p2, Landroid/os/ServiceSpecificException;

    invoke-virtual {p1}, Ljava/lang/Exception;->getMessage()Ljava/lang/String;

    move-result-object p1

    const/16 v0, -0x3e8

    invoke-direct {p2, v0, p1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p2

    :catch_1
    move-exception p1

    new-instance p2, Landroid/os/ServiceSpecificException;

    invoke-virtual {p1}, Ljavax/crypto/IllegalBlockSizeException;->getMessage()Ljava/lang/String;

    move-result-object p1

    const/16 v0, -0x15

    invoke-direct {p2, v0, p1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p2

    :catch_2
    move-exception p1

    new-instance p2, Landroid/os/ServiceSpecificException;

    invoke-virtual {p1}, Ljavax/crypto/BadPaddingException;->getMessage()Ljava/lang/String;

    move-result-object p1

    const/16 v0, -0x26

    invoke-direct {p2, v0, p1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p2
    :try_end_1
    .catchall {:try_start_1 .. :try_end_1} :catchall_0

    :goto_1
    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->unregisterOperation(Landroid/system/keystore2/IKeystoreOperation;)V

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->updateKeyMaxUsageCount()V

    throw p1
.end method

.method public blacklist update([B)[B
    .locals 1

    invoke-virtual {p0}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->checkOperationLifecycle()V

    invoke-virtual {p0, p1}, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->checkInputLength([B)V

    :try_start_0
    iget-object v0, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->cipher:Ljavax/crypto/Cipher;

    if-eqz v0, :cond_0

    invoke-virtual {v0, p1}, Ljavax/crypto/Cipher;->update([B)[B

    goto :goto_0

    :cond_0
    iget-object p0, p0, Lio/nevaos/neva/KeyboxOperationUtils$SignOperation;->signature:Ljava/security/Signature;

    if-eqz p0, :cond_1

    invoke-virtual {p0, p1}, Ljava/security/Signature;->update([B)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    :cond_1
    :goto_0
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
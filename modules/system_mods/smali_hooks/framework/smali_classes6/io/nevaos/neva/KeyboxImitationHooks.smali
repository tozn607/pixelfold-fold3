.class public final Lio/nevaos/neva/KeyboxImitationHooks;
.super Ljava/lang/Object;
.source "KeyboxImitationHooks.java"


# static fields
.field private static final blacklist DEBUG:Z = false

.field private static final blacklist TAG:Ljava/lang/String; = "KeyboxImitationHooks"

.field private static blacklist sSecurityLevel:Landroid/system/keystore2/IKeystoreSecurityLevel;

.field private static blacklist sSecurityLevelType:I


# direct methods
.method static constructor blacklist <clinit>()V
    .locals 1

    new-instance v0, Lio/nevaos/neva/KeyboxImitationHooks$1;

    invoke-direct {v0}, Lio/nevaos/neva/KeyboxImitationHooks$1;-><init>()V

    sput-object v0, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevel:Landroid/system/keystore2/IKeystoreSecurityLevel;

    const/4 v0, 0x1

    sput v0, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    return-void
.end method

.method private constructor blacklist <init>()V
    .locals 0

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method

.method private static blacklist buildMetadata(Ljava/util/List;Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;Landroid/system/keystore2/KeyDescriptor;II)Landroid/system/keystore2/KeyMetadata;
    .locals 9
    .annotation system Ldalvik/annotation/Signature;
        value = {
            "(",
            "Ljava/util/List<",
            "Ljava/security/cert/Certificate;",
            ">;",
            "Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;",
            "Landroid/system/keystore2/KeyDescriptor;",
            "II)",
            "Landroid/system/keystore2/KeyMetadata;"
        }
    .end annotation

    const/4 v0, 0x0

    :try_start_0
    new-instance v1, Landroid/system/keystore2/KeyMetadata;

    invoke-direct {v1}, Landroid/system/keystore2/KeyMetadata;-><init>()V

    const/4 v2, 0x0

    if-eqz p0, :cond_0

    invoke-interface {p0}, Ljava/util/List;->isEmpty()Z

    move-result v3

    if-nez v3, :cond_0

    new-array v3, v2, [Ljava/security/cert/Certificate;

    invoke-interface {p0, v3}, Ljava/util/List;->toArray([Ljava/lang/Object;)[Ljava/lang/Object;

    move-result-object p0

    check-cast p0, [Ljava/security/cert/Certificate;

    invoke-static {v1, p0}, Lio/nevaos/neva/KeyboxUtils;->putCertificateChain(Landroid/system/keystore2/KeyMetadata;[Ljava/security/cert/Certificate;)V

    :cond_0
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J

    move-result-wide v3

    iput-wide v3, v1, Landroid/system/keystore2/KeyMetadata;->modificationTimeMs:J

    iput p3, v1, Landroid/system/keystore2/KeyMetadata;->keySecurityLevel:I

    new-instance p0, Landroid/system/keystore2/KeyDescriptor;

    invoke-direct {p0}, Landroid/system/keystore2/KeyDescriptor;-><init>()V

    const/4 v3, 0x4

    iput v3, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    iget-object p2, p2, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {p2}, Ljava/lang/String;->hashCode()I

    move-result p2

    int-to-long v3, p2

    iput-wide v3, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    iput-object v0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    iput-object v0, p0, Landroid/system/keystore2/KeyDescriptor;->blob:[B

    iput-object p0, v1, Landroid/system/keystore2/KeyMetadata;->key:Landroid/system/keystore2/KeyDescriptor;

    new-instance p0, Ljava/util/ArrayList;

    invoke-direct {p0}, Ljava/util/ArrayList;-><init>()V

    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    invoke-interface {p2}, Ljava/util/List;->iterator()Ljava/util/Iterator;

    move-result-object p2

    :goto_0
    invoke-interface {p2}, Ljava/util/Iterator;->hasNext()Z

    move-result v3

    if-eqz v3, :cond_1

    invoke-interface {p2}, Ljava/util/Iterator;->next()Ljava/lang/Object;

    move-result-object v3

    check-cast v3, Ljava/lang/Integer;

    new-instance v4, Landroid/system/keystore2/Authorization;

    invoke-direct {v4}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v5, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v5}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v5, v4, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, v4, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v6, 0x20000001

    iput v6, v5, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v5, v4, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-virtual {v3}, Ljava/lang/Integer;->intValue()I

    move-result v3

    invoke-static {v3}, Landroid/hardware/security/keymint/KeyParameterValue;->keyPurpose(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v3

    iput-object v3, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, v4, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, v4}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    goto :goto_0

    :cond_1
    iget p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    const/4 v3, -0x1

    if-eq p2, v3, :cond_2

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v4, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v4}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v4, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v4, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v5, 0x10000002

    iput v5, v4, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v4, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v5, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    invoke-static {v5}, Landroid/hardware/security/keymint/KeyParameterValue;->algorithm(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v5

    iput-object v5, v4, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_2
    iget p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->keySize:I

    if-eq p2, v3, :cond_3

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v4, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v4}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v4, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v4, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v5, 0x30000003

    iput v5, v4, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v4, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v5, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->keySize:I

    invoke-static {v5}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v5

    iput-object v5, v4, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_3
    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->digest:Ljava/util/List;

    invoke-interface {p2}, Ljava/util/List;->iterator()Ljava/util/Iterator;

    move-result-object p2

    :goto_1
    invoke-interface {p2}, Ljava/util/Iterator;->hasNext()Z

    move-result v4

    if-eqz v4, :cond_4

    invoke-interface {p2}, Ljava/util/Iterator;->next()Ljava/lang/Object;

    move-result-object v4

    check-cast v4, Ljava/lang/Integer;

    new-instance v5, Landroid/system/keystore2/Authorization;

    invoke-direct {v5}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v6, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v6}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v6, v5, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v6, v5, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v7, 0x20000005

    iput v7, v6, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v6, v5, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-virtual {v4}, Ljava/lang/Integer;->intValue()I

    move-result v4

    invoke-static {v4}, Landroid/hardware/security/keymint/KeyParameterValue;->digest(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v4

    iput-object v4, v6, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, v5, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, v5}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    goto :goto_1

    :cond_4
    invoke-static {}, Lio/nevaos/neva/KeyboxUtils;->getKeymasterVersion()I

    move-result p2

    const/16 v4, 0x64

    if-lt p2, v4, :cond_5

    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->mgfDigest:Ljava/util/List;

    invoke-interface {p2}, Ljava/util/List;->iterator()Ljava/util/Iterator;

    move-result-object p2

    :goto_2
    invoke-interface {p2}, Ljava/util/Iterator;->hasNext()Z

    move-result v5

    if-eqz v5, :cond_5

    invoke-interface {p2}, Ljava/util/Iterator;->next()Ljava/lang/Object;

    move-result-object v5

    check-cast v5, Ljava/lang/Integer;

    new-instance v6, Landroid/system/keystore2/Authorization;

    invoke-direct {v6}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v7, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v7}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v7, v6, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v7, v6, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v8, 0x200000cb

    iput v8, v7, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v7, v6, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-virtual {v5}, Ljava/lang/Integer;->intValue()I

    move-result v5

    invoke-static {v5}, Landroid/hardware/security/keymint/KeyParameterValue;->digest(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v5

    iput-object v5, v7, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, v6, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, v6}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    goto :goto_2

    :cond_5
    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->padding:Ljava/util/List;

    invoke-interface {p2}, Ljava/util/List;->iterator()Ljava/util/Iterator;

    move-result-object p2

    :goto_3
    invoke-interface {p2}, Ljava/util/Iterator;->hasNext()Z

    move-result v5

    if-eqz v5, :cond_6

    invoke-interface {p2}, Ljava/util/Iterator;->next()Ljava/lang/Object;

    move-result-object v5

    check-cast v5, Ljava/lang/Integer;

    new-instance v6, Landroid/system/keystore2/Authorization;

    invoke-direct {v6}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v7, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v7}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v7, v6, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v7, v6, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v8, 0x20000006

    iput v8, v7, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v7, v6, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-virtual {v5}, Ljava/lang/Integer;->intValue()I

    move-result v5

    invoke-static {v5}, Landroid/hardware/security/keymint/KeyParameterValue;->paddingMode(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v5

    iput-object v5, v7, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, v6, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, v6}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    goto :goto_3

    :cond_6
    iget p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->ecCurve:I

    if-eq p2, v3, :cond_7

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v5, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v5}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v6, 0x1000000a

    iput v6, v5, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v6, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->ecCurve:I

    invoke-static {v6}, Landroid/hardware/security/keymint/KeyParameterValue;->ecCurve(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v6

    iput-object v6, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_7
    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->rsaPublicExponent:Ljava/math/BigInteger;

    if-eqz p2, :cond_8

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v5, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v5}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v6, 0x500000c8

    iput v6, v5, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v6, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->rsaPublicExponent:Ljava/math/BigInteger;

    invoke-virtual {v6}, Ljava/math/BigInteger;->longValue()J

    move-result-wide v6

    invoke-static {v6, v7}, Landroid/hardware/security/keymint/KeyParameterValue;->longInteger(J)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v6

    iput-object v6, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_8
    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->activeDateTime:Ljava/util/Date;

    if-eqz p2, :cond_9

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v5, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v5}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v6, 0x60000190

    iput v6, v5, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v6, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->activeDateTime:Ljava/util/Date;

    invoke-virtual {v6}, Ljava/util/Date;->getTime()J

    move-result-wide v6

    invoke-static {v6, v7}, Landroid/hardware/security/keymint/KeyParameterValue;->dateTime(J)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v6

    iput-object v6, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_9
    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->originationExpireDateTime:Ljava/util/Date;

    if-eqz p2, :cond_a

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v5, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v5}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v6, 0x60000191

    iput v6, v5, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v6, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->originationExpireDateTime:Ljava/util/Date;

    invoke-virtual {v6}, Ljava/util/Date;->getTime()J

    move-result-wide v6

    invoke-static {v6, v7}, Landroid/hardware/security/keymint/KeyParameterValue;->dateTime(J)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v6

    iput-object v6, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_a
    iget-object p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->usageExpireDateTime:Ljava/util/Date;

    if-eqz p2, :cond_b

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v5, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v5}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v6, 0x60000192

    iput v6, v5, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v5, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v6, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->usageExpireDateTime:Ljava/util/Date;

    invoke-virtual {v6}, Ljava/util/Date;->getTime()J

    move-result-wide v6

    invoke-static {v6, v7}, Landroid/hardware/security/keymint/KeyParameterValue;->dateTime(J)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v6

    iput-object v6, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_b
    iget p2, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->usageCountLimit:I

    if-eq p2, v3, :cond_c

    new-instance p2, Landroid/system/keystore2/Authorization;

    invoke-direct {p2}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance v3, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {v3}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object v3, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v3, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v5, 0x30000195

    iput v5, v3, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object v3, p2, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget p1, p1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->usageCountLimit:I

    invoke-static {p1}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p1

    iput-object p1, v3, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput v4, p2, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p2}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    :cond_c
    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v3, 0x700001f7

    iput v3, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const/4 v3, 0x1

    invoke-static {v3}, Landroid/hardware/security/keymint/KeyParameterValue;->boolValue(Z)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v5

    iput-object v5, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v5, 0x600002bd

    iput v5, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J

    move-result-wide v5

    invoke-static {v5, v6}, Landroid/hardware/security/keymint/KeyParameterValue;->dateTime(J)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object v5

    iput-object v5, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput v4, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const v4, 0x100002be

    iput v4, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {p4}, Landroid/hardware/security/keymint/KeyParameterValue;->origin(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p4

    iput-object p4, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const p4, 0x300002c1

    iput p4, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {}, Lio/nevaos/neva/KeyboxUtils;->getOSVersion()I

    move-result p4

    invoke-static {p4}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p4

    iput-object p4, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const p4, 0x300002c2

    iput p4, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {v2}, Lio/nevaos/neva/KeyboxUtils;->getSecurityPatchLevel(Z)I

    move-result p4

    invoke-static {p4}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p4

    iput-object p4, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const p4, 0x300002ce

    iput p4, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {v3}, Lio/nevaos/neva/KeyboxUtils;->getSecurityPatchLevel(Z)I

    move-result p4

    invoke-static {p4}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p4

    iput-object p4, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const p4, 0x300002cf

    iput p4, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {v3}, Lio/nevaos/neva/KeyboxUtils;->getSecurityPatchLevel(Z)I

    move-result p4

    invoke-static {p4}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p4

    iput-object p4, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput p3, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-instance p1, Landroid/system/keystore2/Authorization;

    invoke-direct {p1}, Landroid/system/keystore2/Authorization;-><init>()V

    new-instance p2, Landroid/hardware/security/keymint/KeyParameter;

    invoke-direct {p2}, Landroid/hardware/security/keymint/KeyParameter;-><init>()V

    iput-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    const p3, 0x300001f5

    iput p3, p2, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    iget-object p2, p1, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result p3

    const p4, 0x186a0

    div-int/2addr p3, p4

    invoke-static {p3}, Landroid/hardware/security/keymint/KeyParameterValue;->integer(I)Landroid/hardware/security/keymint/KeyParameterValue;

    move-result-object p3

    iput-object p3, p2, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    iput v2, p1, Landroid/system/keystore2/Authorization;->securityLevel:I

    invoke-interface {p0, p1}, Ljava/util/List;->add(Ljava/lang/Object;)Z

    new-array p1, v2, [Landroid/system/keystore2/Authorization;

    invoke-interface {p0, p1}, Ljava/util/List;->toArray([Ljava/lang/Object;)[Ljava/lang/Object;

    move-result-object p0

    check-cast p0, [Landroid/system/keystore2/Authorization;

    iput-object p0, v1, Landroid/system/keystore2/KeyMetadata;->authorizations:[Landroid/system/keystore2/Authorization;
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    return-object v1

    :catch_0
    move-exception p0

    const-string p1, "KeyboxImitationHooks"

    const-string p2, "Failed to build key metadata"

    invoke-static {p1, p2, p0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    return-object v0
.end method

.method private static blacklist dlog(Ljava/lang/String;)V
    .locals 0

    return-void
.end method

.method public static blacklist onCreateOperation(Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;)Landroid/system/keystore2/CreateOperationResponse;
    .locals 23

    move-object/from16 v0, p0

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v1

    const/4 v2, 0x0

    if-nez v1, :cond_0

    return-object v2

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v1

    if-nez v1, :cond_1

    return-object v2

    :cond_1
    invoke-static {v0}, Lio/nevaos/neva/KeyboxUtils;->fetchKeyData(Landroid/system/keystore2/KeyDescriptor;)Landroid/util/Pair;

    move-result-object v3

    if-nez v3, :cond_2

    return-object v2

    :cond_2
    iget-wide v4, v0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-static {v4, v5}, Ljava/lang/Long;->valueOf(J)Ljava/lang/Long;

    move-result-object v4

    iget v5, v0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    const/4 v6, 0x6

    const/4 v7, 0x1

    if-ne v5, v7, :cond_5

    iget-wide v4, v0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v8

    invoke-virtual {v1, v4, v5, v8}, Lio/nevaos/neva/KeyboxDbHelper;->resolveGrantToKeyId(JI)Ljava/lang/Long;

    move-result-object v4

    if-eqz v4, :cond_4

    iget-wide v8, v0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-virtual {v1, v8, v9}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyGrantAccessVector(J)I

    move-result v0

    and-int/lit16 v0, v0, 0x100

    if-eqz v0, :cond_3

    goto :goto_0

    :cond_3
    new-instance v0, Landroid/os/ServiceSpecificException;

    const-string v1, "USE permission not granted"

    invoke-direct {v0, v6, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_4
    new-instance v0, Landroid/os/ServiceSpecificException;

    const/4 v1, 0x7

    const-string v2, "Granted key id could not be resolved"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_5
    :goto_0
    iget-object v0, v3, Landroid/util/Pair;->second:Ljava/lang/Object;

    check-cast v0, Landroid/system/keystore2/KeyMetadata;

    iget-object v0, v0, Landroid/system/keystore2/KeyMetadata;->authorizations:[Landroid/system/keystore2/Authorization;

    invoke-static {v0}, Lio/nevaos/neva/KeyboxUtils;->getAlgorithmFromAuthorizations([Landroid/system/keystore2/Authorization;)Ljava/lang/String;

    move-result-object v0

    if-eqz v0, :cond_3c

    new-instance v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;

    move-object/from16 v8, p1

    invoke-direct {v5, v8}, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;-><init>([Landroid/hardware/security/keymint/KeyParameter;)V

    iget-object v8, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    invoke-interface {v8}, Ljava/util/List;->isEmpty()Z

    move-result v8

    if-nez v8, :cond_6

    iget-object v8, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    invoke-interface {v8}, Ljava/util/List;->getFirst()Ljava/lang/Object;

    move-result-object v8

    check-cast v8, Ljava/lang/Integer;

    goto :goto_1

    :cond_6
    move-object v8, v2

    :goto_1
    iget-object v9, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->padding:Ljava/util/List;

    invoke-interface {v9}, Ljava/util/List;->isEmpty()Z

    move-result v9

    if-nez v9, :cond_7

    iget-object v9, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->padding:Ljava/util/List;

    invoke-interface {v9}, Ljava/util/List;->getFirst()Ljava/lang/Object;

    move-result-object v9

    check-cast v9, Ljava/lang/Integer;

    goto :goto_2

    :cond_7
    move-object v9, v2

    :goto_2
    iget-object v10, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->digest:Ljava/util/List;

    invoke-interface {v10}, Ljava/util/List;->isEmpty()Z

    move-result v10

    if-nez v10, :cond_8

    iget-object v2, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->digest:Ljava/util/List;

    invoke-interface {v2}, Ljava/util/List;->getFirst()Ljava/lang/Object;

    move-result-object v2

    check-cast v2, Ljava/lang/Integer;

    :cond_8
    move-object v14, v2

    invoke-static {v14}, Lio/nevaos/neva/KeyboxUtils;->getSignDigest(Ljava/lang/Integer;)Ljava/lang/String;

    move-result-object v2

    if-eqz v8, :cond_3b

    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v10

    const/4 v12, 0x5

    if-eq v10, v12, :cond_3a

    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J

    move-result-wide v15

    if-nez v9, :cond_9

    move v13, v7

    goto :goto_3

    :cond_9
    const/4 v13, 0x0

    :goto_3
    if-nez v14, :cond_a

    move/from16 v17, v7

    goto :goto_4

    :cond_a
    const/16 v17, 0x0

    :goto_4
    iget-object v10, v3, Landroid/util/Pair;->second:Ljava/lang/Object;

    check-cast v10, Landroid/system/keystore2/KeyMetadata;

    iget-object v10, v10, Landroid/system/keystore2/KeyMetadata;->authorizations:[Landroid/system/keystore2/Authorization;

    array-length v11, v10

    const/4 v6, 0x0

    const/16 v18, 0x0

    :goto_5
    if-ge v6, v11, :cond_17

    aget-object v12, v10, v6

    iget-object v7, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v7, v7, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v1, 0x60000190

    if-ne v7, v1, :cond_d

    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v1, v1, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v1}, Landroid/hardware/security/keymint/KeyParameterValue;->getDateTime()J

    move-result-wide v19

    cmp-long v1, v15, v19

    if-ltz v1, :cond_c

    :cond_b
    move-object/from16 v20, v4

    goto/16 :goto_6

    :cond_c
    new-instance v0, Landroid/os/ServiceSpecificException;

    const/16 v1, -0x18

    invoke-direct {v0, v1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_d
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v1, v1, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v7, 0x20000005

    if-ne v1, v7, :cond_e

    if-eqz v14, :cond_b

    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v1, v1, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v1}, Landroid/hardware/security/keymint/KeyParameterValue;->getDigest()I

    move-result v1

    invoke-virtual {v14}, Ljava/lang/Integer;->intValue()I

    move-result v7

    if-ne v1, v7, :cond_b

    move-object/from16 v20, v4

    const/16 v17, 0x1

    goto/16 :goto_6

    :cond_e
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v1, v1, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v7, 0x60000191

    move-object/from16 v20, v4

    const/16 v4, -0x19

    if-ne v1, v7, :cond_11

    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v1

    const/4 v7, 0x2

    if-eq v1, v7, :cond_f

    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v1

    if-nez v1, :cond_16

    :cond_f
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v1, v1, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v1}, Landroid/hardware/security/keymint/KeyParameterValue;->getDateTime()J

    move-result-wide v21

    cmp-long v1, v15, v21

    if-gtz v1, :cond_10

    goto :goto_6

    :cond_10
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v4}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_11
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v1, v1, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v7, 0x60000192

    if-ne v1, v7, :cond_14

    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v1

    const/4 v7, 0x1

    if-eq v1, v7, :cond_12

    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v1

    const/4 v7, 0x3

    if-ne v1, v7, :cond_16

    :cond_12
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v1, v1, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v1}, Landroid/hardware/security/keymint/KeyParameterValue;->getDateTime()J

    move-result-wide v21

    cmp-long v1, v15, v21

    if-gtz v1, :cond_13

    goto :goto_6

    :cond_13
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v4}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_14
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v1, v1, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v4, 0x20000006

    if-ne v1, v4, :cond_15

    if-eqz v9, :cond_16

    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v1, v1, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v1}, Landroid/hardware/security/keymint/KeyParameterValue;->getPaddingMode()I

    move-result v1

    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v4

    if-ne v1, v4, :cond_16

    const/4 v13, 0x1

    goto :goto_6

    :cond_15
    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v1, v1, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v4, 0x20000001

    if-ne v1, v4, :cond_16

    iget-object v1, v12, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v1, v1, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v1}, Landroid/hardware/security/keymint/KeyParameterValue;->getKeyPurpose()I

    move-result v1

    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v4

    if-ne v1, v4, :cond_16

    const/16 v18, 0x1

    :cond_16
    :goto_6
    add-int/lit8 v6, v6, 0x1

    move-object/from16 v4, v20

    const/4 v7, 0x1

    goto/16 :goto_5

    :cond_17
    move-object/from16 v20, v4

    if-eqz v18, :cond_39

    if-eqz v13, :cond_38

    const/16 v1, -0xd

    if-eqz v17, :cond_37

    invoke-virtual {v0}, Ljava/lang/String;->hashCode()I

    invoke-virtual {v0}, Ljava/lang/String;->hashCode()I

    move-result v4

    const-string v6, "Ed25519"

    const/4 v7, -0x1

    sparse-switch v4, :sswitch_data_0

    goto :goto_7

    :sswitch_0
    const-string v4, "RSA"

    invoke-virtual {v0, v4}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_18

    goto :goto_7

    :cond_18
    const/4 v7, 0x2

    goto :goto_7

    :sswitch_1
    const-string v4, "EC"

    invoke-virtual {v0, v4}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_19

    goto :goto_7

    :cond_19
    const/4 v7, 0x1

    goto :goto_7

    :sswitch_2
    invoke-virtual {v0, v6}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_1a

    goto :goto_7

    :cond_1a
    const/4 v7, 0x0

    :goto_7
    const/16 v0, -0xc

    const/4 v4, -0x2

    packed-switch v7, :pswitch_data_0

    new-instance v0, Landroid/os/ServiceSpecificException;

    const/4 v1, -0x4

    invoke-direct {v0, v1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :pswitch_0
    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const-string v6, "Padding "

    const-string v7, "RSA/None/NoPadding"

    const/16 v10, -0xa

    const/4 v11, 0x1

    if-ne v0, v11, :cond_26

    if-eqz v9, :cond_25

    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v0

    if-ne v0, v11, :cond_1b

    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v2, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v2, Ljava/security/KeyPair;

    invoke-virtual {v2}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v2

    invoke-static {v0, v1, v2, v7}, Lio/nevaos/neva/KeyboxOperationUtils;->getDecryptOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_1b
    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v7, 0x2

    if-ne v0, v7, :cond_23

    if-eqz v14, :cond_22

    invoke-virtual {v14}, Ljava/lang/Integer;->intValue()I

    move-result v0

    if-eqz v0, :cond_22

    iget-object v0, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->mgfDigest:Ljava/util/List;

    invoke-interface {v0}, Ljava/util/List;->isEmpty()Z

    move-result v0

    if-nez v0, :cond_1c

    iget-object v0, v5, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->mgfDigest:Ljava/util/List;

    invoke-interface {v0}, Ljava/util/List;->getFirst()Ljava/lang/Object;

    move-result-object v0

    check-cast v0, Ljava/lang/Integer;

    invoke-virtual {v0}, Ljava/lang/Integer;->intValue()I

    move-result v1

    goto :goto_8

    :cond_1c
    const/4 v1, 0x2

    :goto_8
    if-eqz v1, :cond_21

    invoke-static {}, Lio/nevaos/neva/KeyboxUtils;->getKeymasterVersion()I

    move-result v0

    const/16 v2, 0x64

    if-lt v0, v2, :cond_20

    iget-object v0, v3, Landroid/util/Pair;->second:Ljava/lang/Object;

    check-cast v0, Landroid/system/keystore2/KeyMetadata;

    iget-object v0, v0, Landroid/system/keystore2/KeyMetadata;->authorizations:[Landroid/system/keystore2/Authorization;

    array-length v2, v0

    const/4 v4, 0x0

    const/4 v10, 0x0

    :goto_9
    if-ge v10, v2, :cond_1e

    aget-object v5, v0, v10

    iget-object v6, v5, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget v6, v6, Landroid/hardware/security/keymint/KeyParameter;->tag:I

    const v7, 0x200000cb

    if-ne v6, v7, :cond_1d

    iget-object v5, v5, Landroid/system/keystore2/Authorization;->keyParameter:Landroid/hardware/security/keymint/KeyParameter;

    iget-object v5, v5, Landroid/hardware/security/keymint/KeyParameter;->value:Landroid/hardware/security/keymint/KeyParameterValue;

    invoke-virtual {v5}, Landroid/hardware/security/keymint/KeyParameterValue;->getDigest()I

    move-result v5

    if-ne v5, v1, :cond_1d

    const/4 v4, 0x1

    :cond_1d
    add-int/lit8 v10, v10, 0x1

    goto :goto_9

    :cond_1e
    if-eqz v4, :cond_1f

    goto :goto_a

    :cond_1f
    new-instance v0, Landroid/os/ServiceSpecificException;

    new-instance v2, Ljava/lang/StringBuilder;

    const-string v3, "MGF digest"

    invoke-direct {v2, v3}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {v2, v1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object v1

    const-string v2, " not allowed by key characteristics"

    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v1

    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v1

    const/16 v2, -0x4e

    invoke-direct {v0, v2, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_20
    :goto_a
    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v10

    iget-object v0, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v0, Ljava/security/KeyPair;

    invoke-virtual {v0}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v12

    new-instance v0, Ljava/lang/StringBuilder;

    const-string v2, "RSA/None/OAEPWith"

    invoke-direct {v0, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-static {v14}, Lio/nevaos/neva/KeyboxUtils;->getDecryptDigest(Ljava/lang/Integer;)Ljava/lang/String;

    move-result-object v2

    invoke-virtual {v0, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v0

    const-string v2, "AndMGF1Padding"

    invoke-virtual {v0, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v0

    invoke-virtual {v0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v13

    invoke-static {v1}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;

    move-result-object v15

    invoke-static/range {v10 .. v15}, Lio/nevaos/neva/KeyboxOperationUtils;->getDecryptOperation(JLjava/security/PrivateKey;Ljava/lang/String;Ljava/lang/Integer;Ljava/lang/Integer;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_21
    new-instance v0, Landroid/os/ServiceSpecificException;

    const/16 v1, -0x4f

    const-string v2, "MGF digest cannot be NONE for RSA-OAEP"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_22
    new-instance v0, Landroid/os/ServiceSpecificException;

    const-string v2, "Digest required for RSA-OAEP"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_23
    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v1, 0x4

    if-ne v0, v1, :cond_24

    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v2, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v2, Ljava/security/KeyPair;

    invoke-virtual {v2}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v2

    const-string v3, "RSA/None/PKCS1Padding"

    invoke-static {v0, v1, v2, v3}, Lio/nevaos/neva/KeyboxOperationUtils;->getDecryptOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_24
    new-instance v0, Landroid/os/ServiceSpecificException;

    new-instance v1, Ljava/lang/StringBuilder;

    invoke-direct {v1, v6}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {v1, v9}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;

    move-result-object v1

    const-string v2, " unsupported with KeyPurpose::DECRYPT"

    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v1

    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v1

    invoke-direct {v0, v10, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_25
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v10}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_26
    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v5, 0x2

    if-ne v0, v5, :cond_2f

    if-eqz v9, :cond_2e

    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v11, 0x1

    if-ne v0, v11, :cond_29

    if-eqz v14, :cond_28

    invoke-virtual {v14}, Ljava/lang/Integer;->intValue()I

    move-result v0

    if-nez v0, :cond_27

    goto :goto_b

    :cond_27
    new-instance v0, Landroid/os/ServiceSpecificException;

    const-string v2, "Unpadded RSA sign requires Digest::None"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_28
    :goto_b
    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v2, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v2, Ljava/security/KeyPair;

    invoke-virtual {v2}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v2

    invoke-static {v0, v1, v2, v7}, Lio/nevaos/neva/KeyboxOperationUtils;->getSignOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_29
    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v7, 0x3

    if-ne v0, v7, :cond_2b

    if-eqz v2, :cond_2a

    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v3, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v3, Ljava/security/KeyPair;

    invoke-virtual {v3}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v3

    new-instance v4, Ljava/lang/StringBuilder;

    invoke-direct {v4}, Ljava/lang/StringBuilder;-><init>()V

    invoke-virtual {v4, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v2

    const-string v4, "withRSA/PSS"

    invoke-virtual {v2, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v2

    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v2

    invoke-static {v0, v1, v3, v2}, Lio/nevaos/neva/KeyboxOperationUtils;->getSignOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_2a
    new-instance v0, Landroid/os/ServiceSpecificException;

    const-string v2, "Digest required for RSA-PSS"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_2b
    invoke-virtual {v9}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v4, 0x5

    if-ne v0, v4, :cond_2d

    if-eqz v2, :cond_2c

    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v3, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v3, Ljava/security/KeyPair;

    invoke-virtual {v3}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v3

    new-instance v4, Ljava/lang/StringBuilder;

    invoke-direct {v4}, Ljava/lang/StringBuilder;-><init>()V

    invoke-virtual {v4, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v2

    const-string v4, "withRSA"

    invoke-virtual {v2, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v2

    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v2

    invoke-static {v0, v1, v3, v2}, Lio/nevaos/neva/KeyboxOperationUtils;->getSignOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_2c
    new-instance v0, Landroid/os/ServiceSpecificException;

    const-string v2, "Digest required for RSA-PKCS_1_5_SIGN"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_2d
    new-instance v0, Landroid/os/ServiceSpecificException;

    new-instance v1, Ljava/lang/StringBuilder;

    invoke-direct {v1, v6}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {v1, v9}, Ljava/lang/StringBuilder;->append(Ljava/lang/Object;)Ljava/lang/StringBuilder;

    move-result-object v1

    const-string v2, " unsupported with KeyPurpose::SIGN"

    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v1

    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v1

    invoke-direct {v0, v10, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_2e
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v10}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_2f
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v4}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :pswitch_1
    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v1

    const/4 v7, 0x2

    if-ne v1, v7, :cond_32

    if-eqz v14, :cond_31

    if-eqz v2, :cond_31

    invoke-virtual {v14}, Ljava/lang/Integer;->intValue()I

    move-result v1

    const/4 v11, 0x1

    if-eq v1, v11, :cond_30

    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v3, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v3, Ljava/security/KeyPair;

    invoke-virtual {v3}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v3

    new-instance v4, Ljava/lang/StringBuilder;

    invoke-direct {v4}, Ljava/lang/StringBuilder;-><init>()V

    invoke-virtual {v4, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v2

    const-string v4, "withECDSA"

    invoke-virtual {v2, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object v2

    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v2

    invoke-static {v0, v1, v3, v2}, Lio/nevaos/neva/KeyboxOperationUtils;->getSignOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_30
    new-instance v1, Landroid/os/ServiceSpecificException;

    const-string v2, "Digest::MD5 unsupported for EC signing"

    invoke-direct {v1, v0, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v1

    :cond_31
    new-instance v1, Landroid/os/ServiceSpecificException;

    invoke-direct {v1, v0}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v1

    :cond_32
    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v0

    const/4 v1, 0x6

    if-ne v0, v1, :cond_33

    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v2, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v2, Ljava/security/KeyPair;

    invoke-virtual {v2}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v2

    invoke-static {v0, v1, v2}, Lio/nevaos/neva/KeyboxOperationUtils;->getKeyAgreementOperation(JLjava/security/PrivateKey;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_33
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v4}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :pswitch_2
    invoke-virtual {v8}, Ljava/lang/Integer;->intValue()I

    move-result v1

    const/4 v7, 0x2

    if-ne v1, v7, :cond_36

    if-eqz v14, :cond_35

    invoke-virtual {v14}, Ljava/lang/Integer;->intValue()I

    move-result v1

    if-nez v1, :cond_34

    goto :goto_c

    :cond_34
    new-instance v1, Landroid/os/ServiceSpecificException;

    const-string v2, "Ed25519 only supports Digest::None"

    invoke-direct {v1, v0, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v1

    :cond_35
    :goto_c
    invoke-virtual/range {v20 .. v20}, Ljava/lang/Long;->longValue()J

    move-result-wide v0

    iget-object v2, v3, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v2, Ljava/security/KeyPair;

    invoke-virtual {v2}, Ljava/security/KeyPair;->getPrivate()Ljava/security/PrivateKey;

    move-result-object v2

    invoke-static {v0, v1, v2, v6}, Lio/nevaos/neva/KeyboxOperationUtils;->getSignOperation(JLjava/security/PrivateKey;Ljava/lang/String;)Landroid/system/keystore2/CreateOperationResponse;

    move-result-object v0

    return-object v0

    :cond_36
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v4}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_37
    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_38
    new-instance v0, Landroid/os/ServiceSpecificException;

    const/16 v1, -0xb

    invoke-direct {v0, v1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_39
    new-instance v0, Landroid/os/ServiceSpecificException;

    const/4 v1, -0x3

    invoke-direct {v0, v1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_3a
    const/4 v1, -0x3

    new-instance v0, Landroid/os/ServiceSpecificException;

    invoke-direct {v0, v1}, Landroid/os/ServiceSpecificException;-><init>(I)V

    throw v0

    :cond_3b
    new-instance v0, Landroid/os/ServiceSpecificException;

    const/16 v1, -0x26

    const-string v2, "No operation purpose specified"

    invoke-direct {v0, v1, v2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    :cond_3c
    new-instance v0, Landroid/os/ServiceSpecificException;

    const-string v1, "Key algorithm could not be obtained"

    const/4 v2, 0x4

    invoke-direct {v0, v2, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw v0

    nop

    :sswitch_data_0
    .sparse-switch
        -0x1073ed65 -> :sswitch_2
        0x89e -> :sswitch_1
        0x13e20 -> :sswitch_0
    .end sparse-switch

    :pswitch_data_0
    .packed-switch 0x0
        :pswitch_2
        :pswitch_1
        :pswitch_0
    .end packed-switch
.end method

.method public static blacklist onDeleteKey(Landroid/system/keystore2/KeyDescriptor;)Z
    .locals 7

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return v1

    :cond_0
    iget v0, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    const/4 v2, 0x4

    const/4 v3, 0x1

    if-eqz v0, :cond_1

    iget v0, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    if-eq v0, v3, :cond_1

    iget v0, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    if-eq v0, v2, :cond_1

    return v1

    :cond_1
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v0

    if-nez v0, :cond_2

    return v1

    :cond_2
    iget-wide v4, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-static {v4, v5}, Ljava/lang/Long;->valueOf(J)Ljava/lang/Long;

    move-result-object v4

    iget v5, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    if-ne v5, v3, :cond_5

    invoke-virtual {v4}, Ljava/lang/Long;->longValue()J

    move-result-wide v4

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v2

    invoke-virtual {v0, v4, v5, v2}, Lio/nevaos/neva/KeyboxDbHelper;->resolveGrantToKeyId(JI)Ljava/lang/Long;

    move-result-object v4

    if-nez v4, :cond_3

    return v1

    :cond_3
    iget-wide v5, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-virtual {v0, v5, v6}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyGrantAccessVector(J)I

    move-result v2

    and-int/2addr v2, v3

    if-eqz v2, :cond_4

    goto :goto_0

    :cond_4
    new-instance p0, Landroid/os/ServiceSpecificException;

    const/4 v0, 0x6

    const-string v1, "DELETE permission not granted"

    invoke-direct {p0, v0, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p0

    :cond_5
    iget v5, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    if-eq v5, v2, :cond_6

    iget-object v2, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v2}, Ljava/lang/String;->hashCode()I

    move-result v2

    int-to-long v4, v2

    invoke-static {v4, v5}, Ljava/lang/Long;->valueOf(J)Ljava/lang/Long;

    move-result-object v4

    :cond_6
    :goto_0
    invoke-virtual {v4}, Ljava/lang/Long;->longValue()J

    move-result-wide v4

    invoke-virtual {v0, v4, v5}, Lio/nevaos/neva/KeyboxDbHelper;->deleteKeyData(J)Z

    move-result v0

    if-eqz v0, :cond_7

    new-instance v0, Ljava/lang/StringBuilder;

    const-string v1, "Deleted key with alias \""

    invoke-direct {v0, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-object p0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v0, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string v0, "\" for uid "

    invoke-virtual {p0, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v0

    invoke-virtual {p0, v0}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    return v3

    :cond_7
    return v1
.end method

.method public static blacklist onGenerateKey(Landroid/system/keystore2/KeyDescriptor;Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;)Landroid/system/keystore2/KeyMetadata;
    .locals 7

    const-string v0, "Generated key with alias \""

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v1

    const/4 v2, 0x0

    if-nez v1, :cond_0

    return-object v2

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyboxUtils;->isCallerSamsungKeystoreUtils()Z

    move-result v1

    if-eqz v1, :cond_1

    return-object v2

    :cond_1
    iget v1, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    if-eqz v1, :cond_2

    return-object v2

    :cond_2
    iget-object v1, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v1}, Ljava/lang/String;->length()I

    move-result v1

    const v3, 0x186a0

    if-le v1, v3, :cond_3

    return-object v2

    :cond_3
    new-instance v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;

    invoke-direct {v1, p2}, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;-><init>([Landroid/hardware/security/keymint/KeyParameter;)V

    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    const/4 v3, 0x3

    const/4 v4, 0x1

    if-eq p2, v3, :cond_4

    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    if-eq p2, v4, :cond_4

    return-object v2

    :cond_4
    sget p2, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    const/4 v5, 0x2

    if-ne p2, v5, :cond_6

    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    if-ne p2, v3, :cond_5

    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->ecCurve:I

    const/4 v3, -0x1

    if-eq p2, v3, :cond_5

    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->ecCurve:I

    if-eq p2, v4, :cond_5

    return-object v2

    :cond_5
    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    if-ne p2, v4, :cond_6

    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->keySize:I

    const/16 v3, 0x800

    if-le p2, v3, :cond_6

    return-object v2

    :cond_6
    iget-object p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    const/4 v3, 0x7

    invoke-static {v3}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;

    move-result-object v3

    invoke-interface {p2, v3}, Ljava/util/List;->contains(Ljava/lang/Object;)Z

    move-result p2

    if-eqz p2, :cond_7

    iget-object p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    invoke-interface {p2}, Ljava/util/List;->size()I

    move-result p2

    if-le p2, v4, :cond_7

    return-object v2

    :cond_7
    :try_start_0
    iget p2, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    sget v3, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    const/4 v6, 0x0

    if-ne v3, v5, :cond_8

    goto :goto_0

    :cond_8
    move v4, v6

    :goto_0
    invoke-static {p2, v4}, Lio/nevaos/neva/KeyboxUtils;->simulateHardwareDelay(IZ)V

    invoke-static {v1}, Lio/nevaos/neva/KeyboxUtils;->generateKeyPair(Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;)Ljava/security/KeyPair;

    move-result-object p2

    sget v3, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    invoke-static {p2, p1, v1, v3, v6}, Lio/nevaos/neva/KeyboxChainGenerator;->generateCertChain(Ljava/security/KeyPair;Landroid/system/keystore2/KeyDescriptor;Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;II)Ljava/util/List;

    move-result-object p1

    if-eqz p1, :cond_c

    invoke-interface {p1}, Ljava/util/List;->isEmpty()Z

    move-result v3

    if-eqz v3, :cond_9

    goto :goto_1

    :cond_9
    sget v3, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    invoke-static {p1, v1, p0, v3, v6}, Lio/nevaos/neva/KeyboxImitationHooks;->buildMetadata(Ljava/util/List;Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;Landroid/system/keystore2/KeyDescriptor;II)Landroid/system/keystore2/KeyMetadata;

    move-result-object p1

    if-nez p1, :cond_a

    return-object v2

    :cond_a
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v1

    if-eqz v1, :cond_b

    iget-object v3, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v1, v3, p2, p1}, Lio/nevaos/neva/KeyboxDbHelper;->storeKeyData(Ljava/lang/String;Ljava/security/KeyPair;Landroid/system/keystore2/KeyMetadata;)V

    :cond_b
    new-instance p2, Ljava/lang/StringBuilder;

    invoke-direct {p2, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-object p0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {p2, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string p2, "\" for uid "

    invoke-virtual {p0, p2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result p2

    invoke-virtual {p0, p2}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    return-object p1

    :cond_c
    :goto_1
    return-object v2

    :catch_0
    move-exception p0

    const-string p1, "KeyboxImitationHooks"

    const-string p2, "Failed to generate key"

    invoke-static {p1, p2, p0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    return-object v2
.end method

.method public static blacklist onGetKeyEntry(Landroid/system/keystore2/KeyDescriptor;)Landroid/system/keystore2/KeyEntryResponse;
    .locals 5

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return-object v1

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v0

    if-nez v0, :cond_1

    return-object v1

    :cond_1
    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->fetchKeyData(Landroid/system/keystore2/KeyDescriptor;)Landroid/util/Pair;

    move-result-object v2

    if-eqz v2, :cond_5

    iget-object v3, v2, Landroid/util/Pair;->second:Ljava/lang/Object;

    if-nez v3, :cond_2

    goto :goto_1

    :cond_2
    iget v1, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    const/4 v3, 0x1

    if-ne v1, v3, :cond_4

    iget-wide v3, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-virtual {v0, v3, v4}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyGrantAccessVector(J)I

    move-result v0

    and-int/lit8 v0, v0, 0x4

    if-eqz v0, :cond_3

    goto :goto_0

    :cond_3
    new-instance p0, Landroid/os/ServiceSpecificException;

    const/4 v0, 0x6

    const-string v1, "GET_INFO permission not granted"

    invoke-direct {p0, v0, v1}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p0

    :cond_4
    :goto_0
    new-instance v0, Landroid/system/keystore2/KeyEntryResponse;

    invoke-direct {v0}, Landroid/system/keystore2/KeyEntryResponse;-><init>()V

    iget-object v1, v2, Landroid/util/Pair;->second:Ljava/lang/Object;

    check-cast v1, Landroid/system/keystore2/KeyMetadata;

    iput-object v1, v0, Landroid/system/keystore2/KeyEntryResponse;->metadata:Landroid/system/keystore2/KeyMetadata;

    sget-object v1, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevel:Landroid/system/keystore2/IKeystoreSecurityLevel;

    iput-object v1, v0, Landroid/system/keystore2/KeyEntryResponse;->iSecurityLevel:Landroid/system/keystore2/IKeystoreSecurityLevel;

    new-instance v1, Ljava/lang/StringBuilder;

    const-string v2, "Retrieved key with alias \""

    invoke-direct {v1, v2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-object p0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v1, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string v1, "\" for uid "

    invoke-virtual {p0, v1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v1

    invoke-virtual {p0, v1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    return-object v0

    :cond_5
    :goto_1
    return-object v1
.end method

.method public static blacklist onGetNumberOfEntries(I)Ljava/lang/Integer;
    .locals 2

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return-object v1

    :cond_0
    if-eqz p0, :cond_1

    return-object v1

    :cond_1
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object p0

    if-nez p0, :cond_2

    return-object v1

    :cond_2
    invoke-virtual {p0, v1}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyEntries(Ljava/lang/String;)[Landroid/system/keystore2/KeyDescriptor;

    move-result-object p0

    if-eqz p0, :cond_3

    array-length v0, p0

    if-lez v0, :cond_3

    new-instance v0, Ljava/lang/StringBuilder;

    const-string v1, "Fetched all key entries count for uid "

    invoke-direct {v0, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v1

    invoke-virtual {v0, v1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object v0

    invoke-virtual {v0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v0

    invoke-static {v0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    array-length p0, p0

    invoke-static {p0}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;

    move-result-object p0

    return-object p0

    :cond_3
    return-object v1
.end method

.method public static blacklist onGrant(Landroid/system/keystore2/KeyDescriptor;II)Landroid/system/keystore2/KeyDescriptor;
    .locals 6

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return-object v1

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v0

    if-nez v0, :cond_1

    return-object v1

    :cond_1
    iget-wide v2, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    iget v4, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    const/4 v5, 0x4

    if-eq v4, v5, :cond_2

    iget-object v2, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v2}, Ljava/lang/String;->hashCode()I

    move-result v2

    int-to-long v2, v2

    :cond_2
    invoke-virtual {v0, v2, v3}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyData(J)Landroid/util/Pair;

    move-result-object v4

    if-nez v4, :cond_3

    return-object v1

    :cond_3
    and-int/lit8 v4, p2, 0x8

    if-nez v4, :cond_4

    new-instance v4, Landroid/system/keystore2/KeyDescriptor;

    invoke-direct {v4}, Landroid/system/keystore2/KeyDescriptor;-><init>()V

    const/4 v5, 0x1

    iput v5, v4, Landroid/system/keystore2/KeyDescriptor;->domain:I

    invoke-virtual {v0, v2, v3, p1, p2}, Lio/nevaos/neva/KeyboxDbHelper;->createGrant(JII)J

    move-result-wide v2

    iput-wide v2, v4, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    iput-object v1, v4, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    iput-object v1, v4, Landroid/system/keystore2/KeyDescriptor;->blob:[B

    new-instance p2, Ljava/lang/StringBuilder;

    const-string v0, "Called grant for key with alias \""

    invoke-direct {p2, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-object p0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {p2, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string p2, "\" to uid "

    invoke-virtual {p0, p2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    return-object v4

    :cond_4
    new-instance p0, Landroid/os/ServiceSpecificException;

    const/4 p1, 0x6

    const-string p2, "GRANT permission cannot be granted"

    invoke-direct {p0, p1, p2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p0
.end method

.method public static blacklist onImportKey(Landroid/system/keystore2/KeyDescriptor;[Landroid/hardware/security/keymint/KeyParameter;[B)Landroid/system/keystore2/KeyMetadata;
    .locals 6

    const-string v0, "Imported key with alias \""

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v1

    const/4 v2, 0x0

    if-nez v1, :cond_0

    return-object v2

    :cond_0
    iget v1, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    if-eqz v1, :cond_1

    return-object v2

    :cond_1
    iget-object v1, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v1}, Ljava/lang/String;->length()I

    move-result v1

    const v3, 0x186a0

    if-le v1, v3, :cond_2

    return-object v2

    :cond_2
    new-instance v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;

    invoke-direct {v1, p1}, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;-><init>([Landroid/hardware/security/keymint/KeyParameter;)V

    iget p1, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    const/4 v3, 0x3

    const/4 v4, 0x1

    if-eq p1, v3, :cond_3

    iget p1, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->algorithm:I

    if-eq p1, v4, :cond_3

    return-object v2

    :cond_3
    iget-object p1, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    const/4 v3, 0x7

    invoke-static {v3}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;

    move-result-object v3

    invoke-interface {p1, v3}, Ljava/util/List;->contains(Ljava/lang/Object;)Z

    move-result p1

    if-eqz p1, :cond_4

    iget-object p1, v1, Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;->purpose:Ljava/util/List;

    invoke-interface {p1}, Ljava/util/List;->size()I

    move-result p1

    if-le p1, v4, :cond_4

    return-object v2

    :cond_4
    :try_start_0
    sget p1, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    const/4 v3, 0x2

    if-ne p1, v3, :cond_5

    invoke-static {}, Ljava/util/concurrent/ThreadLocalRandom;->current()Ljava/util/concurrent/ThreadLocalRandom;

    move-result-object p1

    const/16 v4, 0x1e

    invoke-virtual {p1, v4}, Ljava/util/concurrent/ThreadLocalRandom;->nextInt(I)I

    move-result p1

    add-int/lit8 p1, p1, 0x32

    int-to-long v4, p1

    invoke-static {v4, v5}, Ljava/lang/Thread;->sleep(J)V

    goto :goto_0

    :cond_5
    invoke-static {}, Ljava/util/concurrent/ThreadLocalRandom;->current()Ljava/util/concurrent/ThreadLocalRandom;

    move-result-object p1

    const/16 v4, 0x14

    invoke-virtual {p1, v4}, Ljava/util/concurrent/ThreadLocalRandom;->nextInt(I)I

    move-result p1

    add-int/2addr p1, v4

    int-to-long v4, p1

    invoke-static {v4, v5}, Ljava/lang/Thread;->sleep(J)V

    :goto_0
    invoke-static {p2}, Lio/nevaos/neva/KeyboxUtils;->generateKeyPairFromKeyData([B)Ljava/security/KeyPair;

    move-result-object p1

    sget p2, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    invoke-static {p1, v2, v1, p2, v3}, Lio/nevaos/neva/KeyboxChainGenerator;->generateCertChain(Ljava/security/KeyPair;Landroid/system/keystore2/KeyDescriptor;Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;II)Ljava/util/List;

    move-result-object p2

    if-eqz p2, :cond_9

    invoke-interface {p2}, Ljava/util/List;->isEmpty()Z

    move-result v4

    if-eqz v4, :cond_6

    goto :goto_1

    :cond_6
    sget v4, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    invoke-static {p2, v1, p0, v4, v3}, Lio/nevaos/neva/KeyboxImitationHooks;->buildMetadata(Ljava/util/List;Lio/nevaos/neva/KeyboxChainGenerator$KeyGenParameters;Landroid/system/keystore2/KeyDescriptor;II)Landroid/system/keystore2/KeyMetadata;

    move-result-object p2

    if-nez p2, :cond_7

    return-object v2

    :cond_7
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v1

    if-eqz v1, :cond_8

    iget-object v3, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v1, v3, p1, p2}, Lio/nevaos/neva/KeyboxDbHelper;->storeKeyData(Ljava/lang/String;Ljava/security/KeyPair;Landroid/system/keystore2/KeyMetadata;)V

    :cond_8
    new-instance p1, Ljava/lang/StringBuilder;

    invoke-direct {p1, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-object p0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {p1, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string p1, "\" for uid "

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result p1

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V
    :try_end_0
    .catch Ljava/lang/Exception; {:try_start_0 .. :try_end_0} :catch_0

    return-object p2

    :cond_9
    :goto_1
    return-object v2

    :catch_0
    move-exception p0

    const-string p1, "KeyboxImitationHooks"

    const-string p2, "Failed to import key"

    invoke-static {p1, p2, p0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    return-object v2
.end method

.method public static blacklist onListEntries(I)[Landroid/system/keystore2/KeyDescriptor;
    .locals 2

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return-object v1

    :cond_0
    if-eqz p0, :cond_1

    return-object v1

    :cond_1
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object p0

    if-nez p0, :cond_2

    return-object v1

    :cond_2
    invoke-virtual {p0, v1}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyEntries(Ljava/lang/String;)[Landroid/system/keystore2/KeyDescriptor;

    move-result-object p0

    if-eqz p0, :cond_3

    array-length v0, p0

    if-lez v0, :cond_3

    new-instance v0, Ljava/lang/StringBuilder;

    const-string v1, "Fetched all key entries for uid "

    invoke-direct {v0, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v1

    invoke-virtual {v0, v1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object v0

    invoke-virtual {v0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v0

    invoke-static {v0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    return-object p0

    :cond_3
    return-object v1
.end method

.method public static blacklist onListEntriesBatched(ILjava/lang/String;)[Landroid/system/keystore2/KeyDescriptor;
    .locals 2

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return-object v1

    :cond_0
    if-eqz p0, :cond_1

    return-object v1

    :cond_1
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object p0

    if-nez p0, :cond_2

    return-object v1

    :cond_2
    invoke-virtual {p0, p1}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyEntries(Ljava/lang/String;)[Landroid/system/keystore2/KeyDescriptor;

    move-result-object p0

    if-eqz p0, :cond_3

    array-length v0, p0

    if-lez v0, :cond_3

    new-instance v0, Ljava/lang/StringBuilder;

    const-string v1, "Fetched key entries with lastAlias \""

    invoke-direct {v0, v1}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    invoke-virtual {v0, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p1

    const-string v0, "\" for uid "

    invoke-virtual {p1, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p1

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v0

    invoke-virtual {p1, v0}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p1

    invoke-virtual {p1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p1

    invoke-static {p1}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    return-object p0

    :cond_3
    return-object v1
.end method

.method public static blacklist onUngrant(Landroid/system/keystore2/KeyDescriptor;I)Z
    .locals 6

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return v1

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v0

    if-nez v0, :cond_1

    return v1

    :cond_1
    iget-wide v2, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    iget v4, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    const/4 v5, 0x4

    if-eq v4, v5, :cond_2

    iget-object v2, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {v2}, Ljava/lang/String;->hashCode()I

    move-result v2

    int-to-long v2, v2

    :cond_2
    invoke-virtual {v0, v2, v3, p1}, Lio/nevaos/neva/KeyboxDbHelper;->deleteGrant(JI)Z

    move-result p1

    if-eqz p1, :cond_3

    new-instance p1, Ljava/lang/StringBuilder;

    const-string v0, "Called ungrant for key with alias \""

    invoke-direct {p1, v0}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-object p0, p0, Landroid/system/keystore2/KeyDescriptor;->alias:Ljava/lang/String;

    invoke-virtual {p1, p0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string p1, "\" to uid "

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result p1

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    const/4 p0, 0x1

    return p0

    :cond_3
    return v1
.end method

.method public static blacklist onUpdateSubcomponent(Landroid/system/keystore2/KeyDescriptor;[B[B)Z
    .locals 7

    invoke-static {}, Lio/nevaos/neva/KeyProviderManager;->isKeyboxAvailable()Z

    move-result v0

    const/4 v1, 0x0

    if-nez v0, :cond_0

    return v1

    :cond_0
    invoke-static {}, Lio/nevaos/neva/KeyboxDbHelper;->getInstance()Lio/nevaos/neva/KeyboxDbHelper;

    move-result-object v0

    if-nez v0, :cond_1

    return v1

    :cond_1
    invoke-static {p0}, Lio/nevaos/neva/KeyboxUtils;->fetchKeyData(Landroid/system/keystore2/KeyDescriptor;)Landroid/util/Pair;

    move-result-object v2

    if-eqz v2, :cond_6

    iget-object v3, v2, Landroid/util/Pair;->first:Ljava/lang/Object;

    if-eqz v3, :cond_6

    iget-object v3, v2, Landroid/util/Pair;->second:Ljava/lang/Object;

    if-nez v3, :cond_2

    goto :goto_1

    :cond_2
    iget-object v3, v2, Landroid/util/Pair;->second:Ljava/lang/Object;

    check-cast v3, Landroid/system/keystore2/KeyMetadata;

    iput-object p1, v3, Landroid/system/keystore2/KeyMetadata;->certificate:[B

    iput-object p2, v3, Landroid/system/keystore2/KeyMetadata;->certificateChain:[B

    iget-wide p1, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-static {p1, p2}, Ljava/lang/Long;->valueOf(J)Ljava/lang/Long;

    move-result-object p1

    iget p2, p0, Landroid/system/keystore2/KeyDescriptor;->domain:I

    const/4 v4, 0x1

    if-ne p2, v4, :cond_5

    invoke-virtual {p1}, Ljava/lang/Long;->longValue()J

    move-result-wide p1

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result v5

    invoke-virtual {v0, p1, p2, v5}, Lio/nevaos/neva/KeyboxDbHelper;->resolveGrantToKeyId(JI)Ljava/lang/Long;

    move-result-object p1

    if-nez p1, :cond_3

    return v1

    :cond_3
    iget-wide v5, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-virtual {v0, v5, v6}, Lio/nevaos/neva/KeyboxDbHelper;->fetchKeyGrantAccessVector(J)I

    move-result p2

    and-int/lit16 p2, p2, 0x80

    if-eqz p2, :cond_4

    goto :goto_0

    :cond_4
    new-instance p0, Landroid/os/ServiceSpecificException;

    const/4 p1, 0x6

    const-string p2, "UPDATE permission not granted"

    invoke-direct {p0, p1, p2}, Landroid/os/ServiceSpecificException;-><init>(ILjava/lang/String;)V

    throw p0

    :cond_5
    :goto_0
    invoke-virtual {p1}, Ljava/lang/Long;->longValue()J

    move-result-wide p1

    iget-object v1, v2, Landroid/util/Pair;->first:Ljava/lang/Object;

    check-cast v1, Ljava/security/KeyPair;

    invoke-virtual {v0, p1, p2, v1, v3}, Lio/nevaos/neva/KeyboxDbHelper;->updateKeyMaterial(JLjava/security/KeyPair;Landroid/system/keystore2/KeyMetadata;)V

    new-instance p1, Ljava/lang/StringBuilder;

    const-string p2, "Updated key with nspace \""

    invoke-direct {p1, p2}, Ljava/lang/StringBuilder;-><init>(Ljava/lang/String;)V

    iget-wide v0, p0, Landroid/system/keystore2/KeyDescriptor;->nspace:J

    invoke-virtual {p1, v0, v1}, Ljava/lang/StringBuilder;->append(J)Ljava/lang/StringBuilder;

    move-result-object p0

    const-string p1, "\" for uid "

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-static {}, Landroid/os/Binder;->getCallingUid()I

    move-result p1

    invoke-virtual {p0, p1}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;

    move-result-object p0

    invoke-virtual {p0}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object p0

    invoke-static {p0}, Lio/nevaos/neva/KeyboxImitationHooks;->dlog(Ljava/lang/String;)V

    return v4

    :cond_6
    :goto_1
    return v1
.end method

.method public static blacklist setSecurityLevel(Landroid/system/keystore2/IKeystoreSecurityLevel;I)V
    .locals 0

    sput-object p0, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevel:Landroid/system/keystore2/IKeystoreSecurityLevel;

    sput p1, Lio/nevaos/neva/KeyboxImitationHooks;->sSecurityLevelType:I

    return-void
.end method
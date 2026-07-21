#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "SWCaptureRig.generated.h"

class UMaterialInterface;
class USceneCaptureComponent2D;
class UTextureRenderTarget2D;

USTRUCT(BlueprintType)
struct FSWCaptureObject
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite)
	TObjectPtr<AActor> Actor = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite)
	int32 ClassId = 0;

	UPROPERTY(EditAnywhere, BlueprintReadWrite)
	int32 InstanceId = 0;

	UPROPERTY(EditAnywhere, BlueprintReadWrite)
	FString ClassName;
};

UCLASS()
class SYNTHETIC_WORKBENCH_API ASWCaptureRig : public AActor
{
	GENERATED_BODY()

public:
	ASWCaptureRig();

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Synthetic Workbench")
	TObjectPtr<USceneCaptureComponent2D> RgbCapture;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category="Synthetic Workbench")
	TObjectPtr<USceneCaptureComponent2D> MaskCapture;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench")
	TObjectPtr<UMaterialInterface> MaskBaseMaterial;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench")
	TArray<FSWCaptureObject> CaptureObjects;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Camera", meta=(ClampMin="5.0", ClampMax="170.0"))
	float HorizontalFovDegrees = 60.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Output", meta=(ClampMin="1"))
	int32 ImageWidth = 640;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Output", meta=(ClampMin="1"))
	int32 ImageHeight = 480;

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench")
	bool CaptureFrame(int32 Seed, const FString& OutputDirectory, FString& OutError);

private:
	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> RgbTarget;

	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> MaskTarget;

	bool EnsureRenderTargets(FString& OutError);
	bool SaveRenderTarget(UTextureRenderTarget2D* Target, const FString& Filename, FString& OutError) const;
	bool WriteMetadata(int32 Seed, const FString& Filename, FString& OutError) const;
	static FLinearColor InstanceIdToColor(int32 InstanceId);
};


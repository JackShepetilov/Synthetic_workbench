#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "SWCaptureRig.generated.h"

class UMaterialInterface;
class USceneCaptureComponent2D;
class UTextureRenderTarget2D;
class APointLight;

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

USTRUCT(BlueprintType)
struct FSWRandomizationConfig
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float ObjectXMinCm = -8.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float ObjectXMaxCm = 8.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float ObjectYMinCm = -8.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float ObjectYMaxCm = 8.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="deg"))
	float ObjectYawMinDegrees = 0.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="deg"))
	float ObjectYawMaxDegrees = 360.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="deg"))
	float CameraAzimuthMinDegrees = -65.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="deg"))
	float CameraAzimuthMaxDegrees = -40.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm", ClampMin="1.0"))
	float CameraDistanceMinCm = 62.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm", ClampMin="1.0"))
	float CameraDistanceMaxCm = 78.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float CameraHeightMinCm = 30.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float CameraHeightMaxCm = 42.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float CameraTargetHeightMinCm = 8.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="cm"))
	float CameraTargetHeightMaxCm = 14.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="deg", ClampMin="5.0", ClampMax="170.0"))
	float CameraFovMinDegrees = 55.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(Units="deg", ClampMin="5.0", ClampMax="170.0"))
	float CameraFovMaxDegrees = 68.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(ClampMin="0.0"))
	float LightIntensityMin = 10.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(ClampMin="0.0"))
	float LightIntensityMax = 25.0f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, meta=(ClampMin="1"))
	int32 MinimumVisiblePixels = 3000;
};

struct FSWFrameRandomizationSample
{
	int32 FrameIndex = 0;
	int32 FrameSeed = 0;
	FVector ObjectLocation = FVector::ZeroVector;
	FRotator ObjectRotation = FRotator::ZeroRotator;
	float CameraAzimuthDegrees = 0.0f;
	float CameraDistanceCm = 0.0f;
	float CameraHeightCm = 0.0f;
	float CameraTargetHeightCm = 0.0f;
	FVector CameraLocation = FVector::ZeroVector;
	FRotator CameraRotation = FRotator::ZeroRotator;
	float CameraFovDegrees = 60.0f;
	float LightIntensity = 0.0f;
};

struct FSWBatchFrameResult
{
	int32 FrameIndex = 0;
	int32 FrameSeed = 0;
	double GenerationTimeMs = 0.0;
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

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Operator", meta=(DisplayPriority="1"))
	int32 OperatorSeed = 12345;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Operator", meta=(DisplayPriority="2"))
	FString OperatorOutputDirectory = TEXT("Saved/SyntheticWorkbench/Manual/shot_001");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Operator", meta=(DisplayPriority="3", ToolTip="Choose the first unused shot_NNN directory instead of overwriting an existing capture."))
	bool bCreateNewShotDirectory = true;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Operator", meta=(DisplayPriority="4", ToolTip="Copy the active editor viewport location, rotation, and horizontal FOV into the capture rig immediately before capture."))
	bool bUseEditorViewportForCapture = true;

	UPROPERTY(VisibleAnywhere, Transient, BlueprintReadOnly, Category="Synthetic Workbench|Operator", meta=(DisplayPriority="5"))
	FString LastOutputDirectory;

	UPROPERTY(VisibleAnywhere, Transient, BlueprintReadOnly, Category="Synthetic Workbench|Operator", meta=(DisplayPriority="6", MultiLine="true"))
	FString LastOperatorStatus = TEXT("Ready");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="1"))
	int32 BatchBaseSeed = 12345;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="2", ClampMin="1", ClampMax="1000"))
	int32 BatchFrameCount = 10;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="3"))
	FString BatchOutputDirectory = TEXT("Saved/SyntheticWorkbench/Smoke/run_0001");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="4", ToolTip="Choose the first unused run_NNNN directory instead of overwriting an existing batch."))
	bool bCreateNewRunDirectory = true;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="5"))
	TObjectPtr<APointLight> BatchLightActor;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="6"))
	FSWRandomizationConfig BatchRandomization;

	UPROPERTY(VisibleAnywhere, Transient, BlueprintReadOnly, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="7"))
	FString LastBatchOutputDirectory;

	UPROPERTY(VisibleAnywhere, Transient, BlueprintReadOnly, Category="Synthetic Workbench|Batch", meta=(DisplayPriority="8", MultiLine="true"))
	FString LastBatchStatus = TEXT("Ready");

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench")
	bool CaptureFrame(int32 Seed, const FString& OutputDirectory, FString& OutError);

	UFUNCTION(BlueprintCallable, Category="Synthetic Workbench|Batch")
	bool CaptureBatch(int32 BaseSeed, int32 FrameCount, const FString& OutputDirectory, FString& OutError);

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="1. Capture + Validate"))
	void CaptureAndValidateFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="2. Capture Only"))
	void CaptureOnlyFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="3. Pilot Capture Rig"))
	void PilotCaptureRigFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="4. Stop Piloting"))
	void StopPilotingFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="5. Sync To Current Viewport"))
	void SyncToCurrentViewportFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="6. Validate Last Capture"))
	void ValidateLastCaptureFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Operator", meta=(DisplayName="7. Open Output Folder"))
	void OpenLastOutputFolderFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Batch", meta=(DisplayName="1. Generate + Validate Batch"))
	void GenerateAndValidateBatchFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Batch", meta=(DisplayName="2. Generate Batch Only"))
	void GenerateBatchOnlyFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Batch", meta=(DisplayName="3. Validate Last Batch"))
	void ValidateLastBatchFromEditor();

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench|Batch", meta=(DisplayName="4. Open Last Batch"))
	void OpenLastBatchFolderFromEditor();

private:
	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> RgbTarget;

	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> MaskTarget;

	bool EnsureRenderTargets(FString& OutError);
	bool SaveRenderTarget(UTextureRenderTarget2D* Target, const FString& Filename, FString& OutError) const;
	bool CaptureFrameIndexed(int32 Seed, int32 FrameIndex, int32 BaseSeed, const FString& OutputDirectory, const FSWFrameRandomizationSample* Sample, FString& OutError);
	bool WriteMetadata(int32 Seed, int32 FrameIndex, int32 BaseSeed, const FSWFrameRandomizationSample* Sample, const FString& Filename, FString& OutError) const;
	bool WriteRunManifest(int32 BaseSeed, int32 FrameCount, const TArray<FSWBatchFrameResult>& FrameResults, const FString& OutputDirectory, FString& OutError) const;
	bool ValidateBatchConfiguration(int32 FrameCount, FString& OutError) const;
	FSWFrameRandomizationSample SampleFrame(int32 BaseSeed, int32 FrameIndex, float ObjectZ, const FRotator& BaseObjectRotation) const;
	void ApplyFrameSample(const FSWFrameRandomizationSample& Sample);
	static int32 DeriveFrameSeed(int32 BaseSeed, int32 FrameIndex);
	FString ResolveConfiguredOutputDirectory(const FString& ConfiguredDirectory, const FString& DefaultDirectory, bool bCreateNewDirectory) const;
	FString ResolveOperatorOutputDirectory(bool bForNewCapture) const;
	FString ResolveBatchOutputDirectory(bool bForNewCapture) const;
	bool SyncCaptureRigToEditorViewport(bool bUpdateStatus);
	bool RunExternalValidator(const FString& OutputDirectory, FString& OutSummary) const;
	bool RunExternalBatchValidator(const FString& OutputDirectory, FString& OutSummary) const;
	void SetOperatorStatus(const FString& Status);
	void SetBatchStatus(const FString& Status);
	static FLinearColor InstanceIdToColor(int32 InstanceId);
};

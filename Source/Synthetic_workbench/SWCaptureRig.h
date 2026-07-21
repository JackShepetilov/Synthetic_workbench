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

	UFUNCTION(BlueprintCallable, CallInEditor, Category="Synthetic Workbench")
	bool CaptureFrame(int32 Seed, const FString& OutputDirectory, FString& OutError);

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

private:
	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> RgbTarget;

	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> MaskTarget;

	bool EnsureRenderTargets(FString& OutError);
	bool SaveRenderTarget(UTextureRenderTarget2D* Target, const FString& Filename, FString& OutError) const;
	bool WriteMetadata(int32 Seed, const FString& Filename, FString& OutError) const;
	FString ResolveOperatorOutputDirectory(bool bForNewCapture) const;
	bool SyncCaptureRigToEditorViewport(bool bUpdateStatus);
	bool RunExternalValidator(const FString& OutputDirectory, FString& OutSummary) const;
	void SetOperatorStatus(const FString& Status);
	static FLinearColor InstanceIdToColor(int32 InstanceId);
};

#include "SWCaptureRig.h"

#include "Components/MeshComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/SceneComponent.h"
#include "ContentStreaming.h"
#include "Engine/PointLight.h"
#include "Engine/Scene.h"
#include "Engine/TextureRenderTarget2D.h"
#include "EngineUtils.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformTime.h"
#include "ImageCore.h"
#include "ImageUtils.h"
#include "Json.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialInterface.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Misc/ScopeExit.h"
#include "RenderingThread.h"

#if WITH_EDITOR
#include "Editor.h"
#include "LevelEditorSubsystem.h"
#include "Subsystems/UnrealEditorSubsystem.h"
#endif

namespace
{
	constexpr int32 RgbSupersampleFactor = 2;
	constexpr int32 M6DomainTrainBaseSeed = 510001;
	constexpr int32 M6DomainValidationBaseSeed = 520001;
	constexpr int32 M6DomainTestBaseSeed = 530001;
	constexpr int32 MaskProxyWarmupCycles = 2;
	thread_local bool GSWM6DomainCaptureActive = false;
	double QuantizeMetadataValue(double Value);

	struct FDomainRandomizationSample
	{
		float WhiteTemperatureKelvin = 6500.0f;
		float WhiteTint = 0.0f;
		float Saturation = 1.0f;
		float Contrast = 1.0f;
		float Gamma = 1.0f;
		float TableRoughness = 0.72f;
		FLinearColor FillLightColor = FLinearColor::White;
	};

	bool IsM6DomainBaseSeed(int32 BaseSeed)
	{
		return BaseSeed == M6DomainTrainBaseSeed
			|| BaseSeed == M6DomainValidationBaseSeed
			|| BaseSeed == M6DomainTestBaseSeed;
	}

	bool IsM6DomainOutputDirectory(const FString& OutputDirectory)
	{
		FString Normalized = OutputDirectory;
		FPaths::NormalizeDirectoryName(Normalized);
		Normalized.ReplaceInline(TEXT("\\"), TEXT("/"));
		return Normalized.Contains(TEXT("/Saved/SyntheticWorkbench/M6/domain_randomized_v4/"));
	}

	FDomainRandomizationSample SampleM6Domain(int32 FrameSeed)
	{
		// Keep this independent from the geometry stream so extending the renderer
		// distribution cannot silently change camera or object placement.
		FRandomStream Stream(FrameSeed ^ 0x4D365244);
		FDomainRandomizationSample Sample;
		Sample.WhiteTemperatureKelvin = Stream.FRandRange(4800.0f, 7800.0f);
		Sample.WhiteTint = Stream.FRandRange(-0.08f, 0.08f);
		Sample.Saturation = Stream.FRandRange(0.82f, 1.18f);
		Sample.Contrast = Stream.FRandRange(0.90f, 1.14f);
		Sample.Gamma = Stream.FRandRange(0.94f, 1.06f);
		Sample.TableRoughness = Stream.FRandRange(0.45f, 0.90f);
		const uint8 Hue = static_cast<uint8>(Stream.RandRange(18, 225));
		const uint8 Saturation = static_cast<uint8>(Stream.RandRange(8, 30));
		Sample.FillLightColor = FLinearColor::MakeFromHSV8(Hue, Saturation, 255);
		return Sample;
	}

	void ApplyM6DomainPostProcess(
		USceneCaptureComponent2D& Capture,
		const FDomainRandomizationSample& Sample)
	{
		FPostProcessSettings& Post = Capture.PostProcessSettings;
		Post.bOverride_WhiteTemp = true;
		Post.WhiteTemp = Sample.WhiteTemperatureKelvin;
		Post.bOverride_WhiteTint = true;
		Post.WhiteTint = Sample.WhiteTint;
		Post.bOverride_ColorSaturation = true;
		Post.ColorSaturation = FVector4(Sample.Saturation, Sample.Saturation, Sample.Saturation, 1.0f);
		Post.bOverride_ColorContrast = true;
		Post.ColorContrast = FVector4(Sample.Contrast, Sample.Contrast, Sample.Contrast, 1.0f);
		Post.bOverride_ColorGamma = true;
		Post.ColorGamma = FVector4(Sample.Gamma, Sample.Gamma, Sample.Gamma, 1.0f);
	}

	TSharedRef<FJsonObject> DomainSampleToJson(const FDomainRandomizationSample& Sample)
	{
		TSharedRef<FJsonObject> Json = MakeShared<FJsonObject>();
		Json->SetNumberField(TEXT("white_temperature_kelvin"), QuantizeMetadataValue(Sample.WhiteTemperatureKelvin));
		Json->SetNumberField(TEXT("white_tint"), QuantizeMetadataValue(Sample.WhiteTint));
		Json->SetNumberField(TEXT("saturation"), QuantizeMetadataValue(Sample.Saturation));
		Json->SetNumberField(TEXT("contrast"), QuantizeMetadataValue(Sample.Contrast));
		Json->SetNumberField(TEXT("gamma"), QuantizeMetadataValue(Sample.Gamma));
		Json->SetNumberField(TEXT("table_roughness"), QuantizeMetadataValue(Sample.TableRoughness));
		Json->SetArrayField(TEXT("fill_light_rgb_linear"), {
			MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Sample.FillLightColor.R)),
			MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Sample.FillLightColor.G)),
			MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Sample.FillLightColor.B)) });
		return Json;
	}

	struct FMaterialRestoreEntry
	{
		TObjectPtr<UMeshComponent> Component;
		TArray<TObjectPtr<UMaterialInterface>> Materials;
	};

	struct FInstanceVisibilityMeasurement
	{
		int32 InstanceId = 0;
		int32 ClassId = 0;
		FString ClassName;
		int64 VisiblePixelCount = 0;
		int64 AmodalPixelCount = 0;
		uint8 SilhouettePeakValue = 0;
		uint8 SilhouetteThresholdValue = 0;
	};

	FString GetOcclusionProfileName(const FSWFrameRandomizationSample* Sample, int32 FrameIndex)
	{
		if (!Sample)
		{
			return TEXT("manual");
		}
		switch (FrameIndex % 3)
		{
		case 0:
			return TEXT("low_occlusion");
		case 1:
			return TEXT("medium_occlusion");
		default:
			return TEXT("hard_occlusion");
		}
	}

	double QuantizeMetadataValue(double Value)
	{
		constexpr double Scale = 1000000.0;
		const double Quantized = FMath::RoundToDouble(Value * Scale) / Scale;
		return FMath::Abs(Quantized) < 0.5 / Scale ? 0.0 : Quantized;
	}

	TArray<TSharedPtr<FJsonValue>> VectorToJson(const FVector& Value)
	{
		return { MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Value.X)), MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Value.Y)), MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Value.Z)) };
	}

	TArray<TSharedPtr<FJsonValue>> RotatorToJson(const FRotator& Value)
	{
		return { MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Value.Pitch)), MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Value.Yaw)), MakeShared<FJsonValueNumber>(QuantizeMetadataValue(Value.Roll)) };
	}
}

ASWCaptureRig::ASWCaptureRig()
{
	PrimaryActorTick.bCanEverTick = false;
	USceneComponent* Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	SetRootComponent(Root);

	RgbCapture = CreateDefaultSubobject<USceneCaptureComponent2D>(TEXT("RgbCapture"));
	RgbCapture->SetupAttachment(Root);
	RgbCapture->bCaptureEveryFrame = false;
	RgbCapture->bCaptureOnMovement = false;
	RgbCapture->CaptureSource = SCS_FinalColorLDR;
	RgbCapture->bIgnoreScreenPercentage = true;
	RgbCapture->bAlwaysPersistRenderingState = false;
	RgbCapture->LODDistanceFactor = 1.0f;
	RgbCapture->ShowFlags.SetAntiAliasing(false);
	RgbCapture->ShowFlags.SetTemporalAA(false);
	RgbCapture->ShowFlags.SetEyeAdaptation(false);
	RgbCapture->ShowFlags.SetMotionBlur(false);
	RgbCapture->ShowFlags.SetDepthOfField(false);
	RgbCapture->ShowFlags.SetBloom(false);
	RgbCapture->ShowFlags.SetLensFlares(false);
	RgbCapture->PostProcessSettings.bOverride_AutoExposureMethod = true;
	RgbCapture->PostProcessSettings.AutoExposureMethod = EAutoExposureMethod::AEM_Manual;
	RgbCapture->PostProcessSettings.bOverride_AutoExposureApplyPhysicalCameraExposure = true;
	RgbCapture->PostProcessSettings.AutoExposureApplyPhysicalCameraExposure = false;
	RgbCapture->PostProcessSettings.bOverride_AutoExposureBias = true;
	RgbCapture->PostProcessSettings.AutoExposureBias = 0.0f;
	RgbCapture->PostProcessSettings.bOverride_MotionBlurAmount = true;
	RgbCapture->PostProcessSettings.MotionBlurAmount = 0.0f;
	RgbCapture->PostProcessSettings.bOverride_DepthOfFieldEnabled = true;
	RgbCapture->PostProcessSettings.DepthOfFieldEnabled = false;
	RgbCapture->PostProcessSettings.bOverride_BloomIntensity = true;
	RgbCapture->PostProcessSettings.BloomIntensity = 0.0f;
	// Dataset capture must not inherit project-wide stochastic lighting. MegaLights
	// samples lights stochastically, while Lumen GI/reflections keep temporal scene
	// state. Conventional deferred direct lighting plus the level skylight is a
	// clearer, repeatable narrow-render baseline for this milestone.
	RgbCapture->PostProcessSettings.bOverride_bMegaLights = true;
	RgbCapture->PostProcessSettings.bMegaLights = false;
	RgbCapture->PostProcessSettings.bOverride_DynamicGlobalIlluminationMethod = true;
	RgbCapture->PostProcessSettings.DynamicGlobalIlluminationMethod = EDynamicGlobalIlluminationMethod::None;
	RgbCapture->PostProcessSettings.bOverride_ReflectionMethod = true;
	RgbCapture->PostProcessSettings.ReflectionMethod = EReflectionMethod::None;
	RgbCapture->PostProcessSettings.bOverride_AmbientOcclusionIntensity = true;
	RgbCapture->PostProcessSettings.AmbientOcclusionIntensity = 0.0f;

	MaskCapture = CreateDefaultSubobject<USceneCaptureComponent2D>(TEXT("MaskCapture"));
	MaskCapture->SetupAttachment(Root);
	MaskCapture->bCaptureEveryFrame = false;
	MaskCapture->bCaptureOnMovement = false;
	MaskCapture->CaptureSource = SCS_FinalColorLDR;
	MaskCapture->PrimitiveRenderMode = ESceneCapturePrimitiveRenderMode::PRM_UseShowOnlyList;
	MaskCapture->ShowFlags.SetAntiAliasing(false);
	MaskCapture->ShowFlags.SetAtmosphere(false);
	MaskCapture->ShowFlags.SetFog(false);
	MaskCapture->ShowFlags.SetLighting(false);
	MaskCapture->ShowFlags.SetPostProcessing(false);
	MaskCapture->ShowFlags.SetBloom(false);
	MaskCapture->ShowFlags.SetMotionBlur(false);
	MaskCapture->ShowFlags.SetTonemapper(false);
}

bool ASWCaptureRig::EnsureRenderTargets(FString& OutError)
{
	if (ImageWidth <= 0 || ImageHeight <= 0)
	{
		OutError = TEXT("Image dimensions must be positive");
		return false;
	}

	auto ConfigureTarget = [this](TObjectPtr<UTextureRenderTarget2D>& Target, const TCHAR* Name, const FLinearColor& ClearColor, int32 Width, int32 Height)
	{
		if (!Target)
		{
			Target = NewObject<UTextureRenderTarget2D>(this, Name, RF_Transient);
		}
		Target->RenderTargetFormat = RTF_RGBA8;
		Target->ClearColor = ClearColor;
		Target->TargetGamma = 1.0f;
		Target->bAutoGenerateMips = false;
		Target->InitAutoFormat(Width, Height);
		Target->UpdateResourceImmediate(true);
	};

	ConfigureTarget(RgbTarget, TEXT("SW_RgbTarget"), FLinearColor::Black, ImageWidth * RgbSupersampleFactor, ImageHeight * RgbSupersampleFactor);
	ConfigureTarget(MaskTarget, TEXT("SW_MaskTarget"), FLinearColor::Black, ImageWidth, ImageHeight);
	RgbCapture->TextureTarget = RgbTarget;
	MaskCapture->TextureTarget = MaskTarget;
	RgbCapture->FOVAngle = HorizontalFovDegrees;
	MaskCapture->FOVAngle = HorizontalFovDegrees;
	return true;
}

bool ASWCaptureRig::SaveRenderTarget(UTextureRenderTarget2D* Target, const FString& Filename, FString& OutError) const
{
	FImage Image;
	if (!FImageUtils::GetRenderTargetImage(Target, Image))
	{
		OutError = FString::Printf(TEXT("Readback failed for %s"), *Filename);
		return false;
	}
	FImage OutputImage;
	const FImage* ImageToSave = &Image;
	if (Image.SizeX != ImageWidth || Image.SizeY != ImageHeight)
	{
		OutputImage.Init(ImageWidth, ImageHeight, Image.Format, Image.GammaSpace);
		FImageCore::ResizeImage(Image, OutputImage, FImageCore::EResizeImageFilter::CubicMitchell);
		ImageToSave = &OutputImage;
	}
	if (!FImageUtils::SaveImageByExtension(*Filename, *ImageToSave, 0))
	{
		OutError = FString::Printf(TEXT("PNG save failed for %s"), *Filename);
		return false;
	}
	return true;
}

FLinearColor ASWCaptureRig::InstanceIdToColor(int32 InstanceId)
{
	const uint32 Id = static_cast<uint32>(FMath::Clamp(InstanceId, 1, 0xFFFFFF));
	return FLinearColor((Id & 0xFF) / 255.0f, ((Id >> 8) & 0xFF) / 255.0f, ((Id >> 16) & 0xFF) / 255.0f, 1.0f);
}

FString ASWCaptureRig::ResolveConfiguredOutputDirectory(
	const FString& ConfiguredDirectory,
	const FString& DefaultDirectory,
	bool bCreateNewDirectory) const
{
	FString Resolved = ConfiguredDirectory.TrimStartAndEnd();
	if (Resolved.IsEmpty())
	{
		Resolved = DefaultDirectory;
	}
	if (FPaths::IsRelative(Resolved))
	{
		Resolved = FPaths::Combine(FPaths::ProjectDir(), Resolved);
	}
	Resolved = FPaths::ConvertRelativePathToFull(Resolved);
	FPaths::NormalizeDirectoryName(Resolved);

	if (!bCreateNewDirectory || !IFileManager::Get().DirectoryExists(*Resolved))
	{
		return Resolved;
	}

	const FString ParentDirectory = FPaths::GetPath(Resolved);
	const FString LeafName = FPaths::GetCleanFilename(Resolved);
	FString Prefix = LeafName + TEXT("_");
	int32 SuffixWidth = 3;
	int32 NextIndex = 1;
	int32 SeparatorIndex = INDEX_NONE;
	if (LeafName.FindLastChar(TEXT('_'), SeparatorIndex))
	{
		const FString NumericSuffix = LeafName.Mid(SeparatorIndex + 1);
		if (!NumericSuffix.IsEmpty() && NumericSuffix.IsNumeric())
		{
			Prefix = LeafName.Left(SeparatorIndex + 1);
			SuffixWidth = NumericSuffix.Len();
			NextIndex = FCString::Atoi(*NumericSuffix) + 1;
		}
	}

	for (int32 Index = NextIndex; Index < NextIndex + 1000000; ++Index)
	{
		const FString CandidateLeaf = FString::Printf(TEXT("%s%0*d"), *Prefix, SuffixWidth, Index);
		FString Candidate = FPaths::Combine(ParentDirectory, CandidateLeaf);
		FPaths::NormalizeDirectoryName(Candidate);
		if (!IFileManager::Get().DirectoryExists(*Candidate))
		{
			return Candidate;
		}
	}

	return Resolved;
}

FString ASWCaptureRig::ResolveOperatorOutputDirectory(bool bForNewCapture) const
{
	return ResolveConfiguredOutputDirectory(
		OperatorOutputDirectory,
		TEXT("Saved/SyntheticWorkbench/Manual/shot_001"),
		bForNewCapture && bCreateNewShotDirectory);
}

FString ASWCaptureRig::ResolveBatchOutputDirectory(bool bForNewCapture) const
{
	return ResolveConfiguredOutputDirectory(
		BatchOutputDirectory,
		TEXT("Saved/SyntheticWorkbench/Smoke/run_0001"),
		bForNewCapture && bCreateNewRunDirectory);
}

bool ASWCaptureRig::SyncCaptureRigToEditorViewport(bool bUpdateStatus)
{
#if WITH_EDITOR
	if (!GEditor)
	{
		SetOperatorStatus(TEXT("VIEWPORT SYNC FAILED: GEditor is unavailable."));
		return false;
	}

	UUnrealEditorSubsystem* UnrealEditorSubsystem = GEditor->GetEditorSubsystem<UUnrealEditorSubsystem>();
	ULevelEditorSubsystem* LevelEditorSubsystem = GEditor->GetEditorSubsystem<ULevelEditorSubsystem>();
	if (!UnrealEditorSubsystem || !LevelEditorSubsystem)
	{
		SetOperatorStatus(TEXT("VIEWPORT SYNC FAILED: editor camera subsystems are unavailable."));
		return false;
	}

	FVector CameraLocation;
	FRotator CameraRotation;
	float ViewportFov = HorizontalFovDegrees;
	if (!UnrealEditorSubsystem->GetLevelViewportCameraInfo(CameraLocation, CameraRotation))
	{
		SetOperatorStatus(TEXT("VIEWPORT SYNC FAILED: no active level viewport camera."));
		return false;
	}
	LevelEditorSubsystem->GetLevelViewportFOV(ViewportFov, NAME_None);

	Modify();
	SetActorLocationAndRotation(CameraLocation, CameraRotation, false, nullptr, ETeleportType::TeleportPhysics);
	HorizontalFovDegrees = FMath::Clamp(ViewportFov, 5.0f, 170.0f);
	RgbCapture->FOVAngle = HorizontalFovDegrees;
	MaskCapture->FOVAngle = HorizontalFovDegrees;
	LevelEditorSubsystem->EditorInvalidateViewports();

	if (bUpdateStatus)
	{
		SetOperatorStatus(FString::Printf(
			TEXT("VIEWPORT SYNCED: location=%s rotation=%s HFOV=%.2f"),
			*CameraLocation.ToCompactString(),
			*CameraRotation.ToCompactString(),
			HorizontalFovDegrees));
	}
	return true;
#else
	SetOperatorStatus(TEXT("VIEWPORT SYNC FAILED: available only in Unreal Editor."));
	return false;
#endif
}

void ASWCaptureRig::SetOperatorStatus(const FString& Status)
{
	LastOperatorStatus = Status;
	UE_LOG(LogTemp, Display, TEXT("SyntheticWorkbench OPERATOR: %s"), *Status);
}

void ASWCaptureRig::SetBatchStatus(const FString& Status)
{
	LastBatchStatus = Status;
	UE_LOG(LogTemp, Display, TEXT("SyntheticWorkbench BATCH: %s"), *Status);
}

bool ASWCaptureRig::RunExternalValidator(const FString& OutputDirectory, FString& OutSummary) const
{
	const FString ValidatorPath = FPaths::ConvertRelativePathToFull(
		FPaths::Combine(FPaths::ProjectDir(), TEXT("Tools/Python/validate_frame.py")));
	if (!FPaths::FileExists(ValidatorPath))
	{
		OutSummary = FString::Printf(TEXT("Validator script not found: %s"), *ValidatorPath);
		return false;
	}

	const FString Arguments = FString::Printf(TEXT("-3 \"%s\" \"%s\""), *ValidatorPath, *OutputDirectory);
	int32 ReturnCode = INDEX_NONE;
	FString StandardOutput;
	FString StandardError;
	const bool bStarted = FPlatformProcess::ExecProcess(
		TEXT("py"),
		*Arguments,
		&ReturnCode,
		&StandardOutput,
		&StandardError,
		*FPaths::ProjectDir());

	if (!bStarted)
	{
		OutSummary = TEXT("Could not start the Windows Python launcher 'py'.");
		return false;
	}
	if (ReturnCode != 0)
	{
		OutSummary = FString::Printf(
			TEXT("Validation failed (exit %d): %s%s"),
			ReturnCode,
			*StandardOutput,
			*StandardError);
		return false;
	}

	OutSummary = FString::Printf(TEXT("VALIDATED: %s"), *OutputDirectory);
	return true;
}

bool ASWCaptureRig::RunExternalBatchValidator(const FString& OutputDirectory, FString& OutSummary) const
{
	const FString ValidatorPath = FPaths::ConvertRelativePathToFull(
		FPaths::Combine(FPaths::ProjectDir(), TEXT("Tools/Python/validate_run.py")));
	if (!FPaths::FileExists(ValidatorPath))
	{
		OutSummary = FString::Printf(TEXT("Batch validator script not found: %s"), *ValidatorPath);
		return false;
	}

	const FString Arguments = FString::Printf(TEXT("-3 \"%s\" \"%s\""), *ValidatorPath, *OutputDirectory);
	int32 ReturnCode = INDEX_NONE;
	FString StandardOutput;
	FString StandardError;
	const bool bStarted = FPlatformProcess::ExecProcess(
		TEXT("py"),
		*Arguments,
		&ReturnCode,
		&StandardOutput,
		&StandardError,
		*FPaths::ProjectDir());

	if (!bStarted)
	{
		OutSummary = TEXT("Could not start the Windows Python launcher 'py'.");
		return false;
	}
	if (ReturnCode != 0)
	{
		OutSummary = FString::Printf(
			TEXT("Batch validation failed (exit %d): %s%s"),
			ReturnCode,
			*StandardOutput,
			*StandardError);
		return false;
	}

	OutSummary = FString::Printf(TEXT("BATCH VALIDATED: %s"), *OutputDirectory);
	return true;
}

void ASWCaptureRig::CaptureOnlyFromEditor()
{
	if (bUseEditorViewportForCapture && !SyncCaptureRigToEditorViewport(false))
	{
		return;
	}

	const FString OutputDirectory = ResolveOperatorOutputDirectory(true);
	FString Error;
	if (!CaptureFrame(OperatorSeed, OutputDirectory, Error))
	{
		SetOperatorStatus(FString::Printf(TEXT("CAPTURE FAILED: %s"), *Error));
		return;
	}
	LastOutputDirectory = OutputDirectory;
	SetOperatorStatus(FString::Printf(TEXT("CAPTURED seed=%d: %s"), OperatorSeed, *OutputDirectory));
}

void ASWCaptureRig::PilotCaptureRigFromEditor()
{
#if WITH_EDITOR
	if (!GEditor)
	{
		SetOperatorStatus(TEXT("PILOT FAILED: GEditor is unavailable."));
		return;
	}
	ULevelEditorSubsystem* LevelEditorSubsystem = GEditor->GetEditorSubsystem<ULevelEditorSubsystem>();
	if (!LevelEditorSubsystem)
	{
		SetOperatorStatus(TEXT("PILOT FAILED: LevelEditorSubsystem is unavailable."));
		return;
	}
	LevelEditorSubsystem->SetLevelViewportFOV(HorizontalFovDegrees, NAME_None);
	LevelEditorSubsystem->PilotLevelActor(this, NAME_None);
	SetOperatorStatus(TEXT("PILOTING CAPTURE RIG: move the viewport, then press Capture + Validate."));
#else
	SetOperatorStatus(TEXT("PILOT FAILED: available only in Unreal Editor."));
#endif
}

void ASWCaptureRig::StopPilotingFromEditor()
{
#if WITH_EDITOR
	if (GEditor)
	{
		if (ULevelEditorSubsystem* LevelEditorSubsystem = GEditor->GetEditorSubsystem<ULevelEditorSubsystem>())
		{
			LevelEditorSubsystem->EjectPilotLevelActor(NAME_None);
			SetOperatorStatus(TEXT("PILOT STOPPED."));
			return;
		}
	}
#endif
	SetOperatorStatus(TEXT("STOP PILOT FAILED: no active level viewport."));
}

void ASWCaptureRig::SyncToCurrentViewportFromEditor()
{
	SyncCaptureRigToEditorViewport(true);
}

void ASWCaptureRig::ValidateLastCaptureFromEditor()
{
	const FString OutputDirectory = LastOutputDirectory.IsEmpty()
		? ResolveOperatorOutputDirectory(false)
		: LastOutputDirectory;
	FString Summary;
	if (!RunExternalValidator(OutputDirectory, Summary))
	{
		SetOperatorStatus(Summary);
		return;
	}
	LastOutputDirectory = OutputDirectory;
	SetOperatorStatus(Summary);
}

void ASWCaptureRig::CaptureAndValidateFromEditor()
{
	CaptureOnlyFromEditor();
	if (!LastOperatorStatus.StartsWith(TEXT("CAPTURED")))
	{
		return;
	}
	ValidateLastCaptureFromEditor();
}

void ASWCaptureRig::OpenLastOutputFolderFromEditor()
{
	const FString OutputDirectory = LastOutputDirectory.IsEmpty()
		? ResolveOperatorOutputDirectory(false)
		: LastOutputDirectory;
	if (!IFileManager::Get().DirectoryExists(*OutputDirectory))
	{
		SetOperatorStatus(FString::Printf(TEXT("Output folder does not exist yet: %s"), *OutputDirectory));
		return;
	}
	FPlatformProcess::ExploreFolder(*OutputDirectory);
	SetOperatorStatus(FString::Printf(TEXT("OPENED: %s"), *OutputDirectory));
}

int32 ASWCaptureRig::DeriveFrameSeed(int32 BaseSeed, int32 FrameIndex)
{
	uint32 Value = static_cast<uint32>(BaseSeed) ^ (0x9E3779B9u * static_cast<uint32>(FrameIndex + 1));
	Value ^= Value >> 16;
	Value *= 0x7FEB352Du;
	Value ^= Value >> 15;
	Value *= 0x846CA68Bu;
	Value ^= Value >> 16;
	return static_cast<int32>(Value & 0x7FFFFFFFu);
}

bool ASWCaptureRig::ValidateBatchConfiguration(int32 FrameCount, FString& OutError) const
{
	if (FrameCount < 1 || FrameCount > 1000)
	{
		OutError = TEXT("Batch frame count must lie in [1, 1000]");
		return false;
	}
	if (CaptureObjects.IsEmpty() || CaptureObjects.Num() > 64)
	{
		OutError = TEXT("Batch capture requires between 1 and 64 registered objects");
		return false;
	}
	TSet<int32> InstanceIds;
	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		if (!IsValid(Entry.Actor) || Entry.ClassId <= 0 || Entry.ClassName.IsEmpty()
			|| Entry.InstanceId <= 0 || Entry.InstanceId > 0xFFFFFF)
		{
			OutError = TEXT("Every capture object needs a valid actor, positive class ID, class name, and 24-bit instance ID");
			return false;
		}
		if (InstanceIds.Contains(Entry.InstanceId))
		{
			OutError = FString::Printf(TEXT("Duplicate instance ID %d in CaptureObjects"), Entry.InstanceId);
			return false;
		}
		InstanceIds.Add(Entry.InstanceId);
	}
	if (!IsValid(BatchLightActor) || !BatchLightActor->PointLightComponent)
	{
		OutError = TEXT("BatchLightActor must reference the tabletop point light");
		return false;
	}

	auto RequireOrderedRange = [&OutError](const TCHAR* Name, float Minimum, float Maximum)
	{
		if (!FMath::IsFinite(Minimum) || !FMath::IsFinite(Maximum) || Minimum > Maximum)
		{
			OutError = FString::Printf(TEXT("Invalid randomization range %s: min=%g max=%g"), Name, Minimum, Maximum);
			return false;
		}
		return true;
	};

	const FSWRandomizationConfig& Config = BatchRandomization;
	if (!RequireOrderedRange(TEXT("object_x_cm"), Config.ObjectXMinCm, Config.ObjectXMaxCm)
		|| !RequireOrderedRange(TEXT("object_y_cm"), Config.ObjectYMinCm, Config.ObjectYMaxCm)
		|| !RequireOrderedRange(TEXT("object_yaw_degrees"), Config.ObjectYawMinDegrees, Config.ObjectYawMaxDegrees)
		|| !RequireOrderedRange(TEXT("camera_azimuth_degrees"), Config.CameraAzimuthMinDegrees, Config.CameraAzimuthMaxDegrees)
		|| !RequireOrderedRange(TEXT("camera_distance_cm"), Config.CameraDistanceMinCm, Config.CameraDistanceMaxCm)
		|| !RequireOrderedRange(TEXT("camera_height_cm"), Config.CameraHeightMinCm, Config.CameraHeightMaxCm)
		|| !RequireOrderedRange(TEXT("camera_target_height_cm"), Config.CameraTargetHeightMinCm, Config.CameraTargetHeightMaxCm)
		|| !RequireOrderedRange(TEXT("camera_fov_degrees"), Config.CameraFovMinDegrees, Config.CameraFovMaxDegrees)
		|| !RequireOrderedRange(TEXT("light_intensity"), Config.LightIntensityMin, Config.LightIntensityMax))
	{
		return false;
	}
	if (Config.CameraDistanceMinCm <= 0.0f)
	{
		OutError = TEXT("Camera distance must be positive");
		return false;
	}
	if (Config.CameraFovMinDegrees < 5.0f || Config.CameraFovMaxDegrees > 170.0f)
	{
		OutError = TEXT("Camera FOV range must lie in [5, 170] degrees");
		return false;
	}
	if (Config.LightIntensityMin < 0.0f || Config.MinimumVisiblePixels < 1)
	{
		OutError = TEXT("Light intensity and minimum visible pixels must be non-negative/positive");
		return false;
	}
	return true;
}

FSWFrameRandomizationSample ASWCaptureRig::SampleFrame(
	int32 BaseSeed,
	int32 FrameIndex,
	float ObjectZ,
	const FRotator& BaseObjectRotation) const
{
	FSWFrameRandomizationSample Sample;
	Sample.FrameIndex = FrameIndex;
	Sample.FrameSeed = DeriveFrameSeed(BaseSeed, FrameIndex);
	FRandomStream Stream(Sample.FrameSeed);
	const FSWRandomizationConfig& Config = BatchRandomization;

	Sample.ObjectLocation = FVector(
		Stream.FRandRange(Config.ObjectXMinCm, Config.ObjectXMaxCm),
		Stream.FRandRange(Config.ObjectYMinCm, Config.ObjectYMaxCm),
		ObjectZ);
	Sample.ObjectRotation = FRotator(
		BaseObjectRotation.Pitch,
		Stream.FRandRange(Config.ObjectYawMinDegrees, Config.ObjectYawMaxDegrees),
		BaseObjectRotation.Roll);
	Sample.CameraAzimuthDegrees = Stream.FRandRange(Config.CameraAzimuthMinDegrees, Config.CameraAzimuthMaxDegrees);
	Sample.CameraDistanceCm = Stream.FRandRange(Config.CameraDistanceMinCm, Config.CameraDistanceMaxCm);
	Sample.CameraHeightCm = Stream.FRandRange(Config.CameraHeightMinCm, Config.CameraHeightMaxCm);
	Sample.CameraTargetHeightCm = Stream.FRandRange(Config.CameraTargetHeightMinCm, Config.CameraTargetHeightMaxCm);
	Sample.CameraFovDegrees = Stream.FRandRange(Config.CameraFovMinDegrees, Config.CameraFovMaxDegrees);
	Sample.LightIntensity = Stream.FRandRange(Config.LightIntensityMin, Config.LightIntensityMax);

	const float AzimuthRadians = FMath::DegreesToRadians(Sample.CameraAzimuthDegrees);
	const FVector CameraTarget(Sample.ObjectLocation.X, Sample.ObjectLocation.Y, Sample.CameraTargetHeightCm);
	Sample.CameraLocation = FVector(
		CameraTarget.X + FMath::Cos(AzimuthRadians) * Sample.CameraDistanceCm,
		CameraTarget.Y + FMath::Sin(AzimuthRadians) * Sample.CameraDistanceCm,
		Sample.CameraHeightCm);
	Sample.CameraRotation = (CameraTarget - Sample.CameraLocation).Rotation();
	return Sample;
}

void ASWCaptureRig::ApplyFrameSample(const FSWFrameRandomizationSample& Sample)
{
	const int32 ObjectCount = CaptureObjects.Num();
	const int32 ActiveCount = ObjectCount == 1 ? 1 : FMath::Min(3, ObjectCount);
	const int32 FirstActiveIndex = ObjectCount == 1 ? 0 : Sample.FrameIndex % ObjectCount;
	const float AzimuthRadians = FMath::DegreesToRadians(Sample.CameraAzimuthDegrees);
	const FVector ScreenRight(-FMath::Sin(AzimuthRadians), FMath::Cos(AzimuthRadians), 0.0f);
	const FVector ViewDepth(FMath::Cos(AzimuthRadians), FMath::Sin(AzimuthRadians), 0.0f);
	const int32 OcclusionPattern = Sample.FrameIndex % 3;
	const float LateralSpacingCm = OcclusionPattern == 0 ? 18.0f : (OcclusionPattern == 1 ? 12.75f : 13.5f);
	const float DepthSpacingCm = OcclusionPattern == 0 ? 0.0f : (OcclusionPattern == 1 ? 27.0f : 32.0f);
	const float LateralJitterCm = OcclusionPattern == 0 ? 1.5f : (OcclusionPattern == 1 ? 1.0f : 0.75f);

	for (int32 ObjectIndex = 0; ObjectIndex < ObjectCount; ++ObjectIndex)
	{
		AActor* ObjectActor = CaptureObjects[ObjectIndex].Actor;
		const int32 ActiveRank = (ObjectIndex - FirstActiveIndex + ObjectCount) % ObjectCount;
		const bool bActive = ActiveRank < ActiveCount;
		ObjectActor->SetActorHiddenInGame(!bActive);
		if (!bActive)
		{
			continue;
		}

		FRandomStream ObjectStream(DeriveFrameSeed(Sample.FrameSeed, ObjectIndex + 101));
		const float CentredRank = static_cast<float>(ActiveRank) - 0.5f * static_cast<float>(ActiveCount - 1);
		const float AlongScreenCm = CentredRank * LateralSpacingCm
			+ ObjectStream.FRandRange(-LateralJitterCm, LateralJitterCm);
		// Depth lanes create image-space overlap without asking meshes to occupy the
		// same tabletop footprint. Rank zero is closest to the camera.
		const float AlongDepthCm = -CentredRank * DepthSpacingCm
			+ ObjectStream.FRandRange(-1.0f, 1.0f);
		FVector ObjectLocation = Sample.ObjectLocation + ScreenRight * AlongScreenCm + ViewDepth * AlongDepthCm;
		ObjectLocation.Z = Sample.ObjectLocation.Z;
		const FRotator ObjectRotation(
			Sample.ObjectRotation.Pitch,
			ObjectStream.FRandRange(BatchRandomization.ObjectYawMinDegrees, BatchRandomization.ObjectYawMaxDegrees),
			Sample.ObjectRotation.Roll);
		ObjectActor->SetActorLocationAndRotation(
			ObjectLocation,
			ObjectRotation,
			false,
			nullptr,
			ETeleportType::TeleportPhysics);
	}
	SetActorLocationAndRotation(
		Sample.CameraLocation,
		Sample.CameraRotation,
		false,
		nullptr,
		ETeleportType::TeleportPhysics);
	HorizontalFovDegrees = Sample.CameraFovDegrees;
	RgbCapture->FOVAngle = HorizontalFovDegrees;
	MaskCapture->FOVAngle = HorizontalFovDegrees;
	BatchLightActor->PointLightComponent->SetIntensity(Sample.LightIntensity);
}

bool ASWCaptureRig::WriteRunManifest(
	int32 BaseSeed,
	int32 FrameCount,
	const TArray<FSWBatchFrameResult>& FrameResults,
	const FString& OutputDirectory,
	FString& OutError) const
{
	TSharedRef<FJsonObject> Root = MakeShared<FJsonObject>();
	Root->SetNumberField(TEXT("schema_version"), 2);
	Root->SetStringField(TEXT("status"), TEXT("complete"));
	Root->SetStringField(TEXT("run_key"), FPaths::GetCleanFilename(OutputDirectory));
	Root->SetNumberField(TEXT("base_seed"), BaseSeed);
	Root->SetNumberField(TEXT("frame_count"), FrameCount);
	Root->SetNumberField(TEXT("width"), ImageWidth);
	Root->SetNumberField(TEXT("height"), ImageHeight);
	Root->SetBoolField(TEXT("generation_time_is_operational_metadata"), true);
	Root->SetStringField(TEXT("placement_policy"), CaptureObjects.Num() == 1
		? TEXT("single_object_uniform_xy_yaw")
		: TEXT("rotating_three_object_measured_occlusion_v4"));
	const bool bM6DomainRandomized = IsM6DomainOutputDirectory(OutputDirectory);
	Root->SetStringField(TEXT("renderer_variant"), bM6DomainRandomized
		? TEXT("domain_randomized_v4")
		: TEXT("narrow_v1"));
	Root->SetStringField(TEXT("mask_proxy_warmup_policy"),
		TEXT("frame_zero_all_registered_target_and_occluder_roles"));
	Root->SetNumberField(TEXT("mask_proxy_warmup_cycles"), MaskProxyWarmupCycles);
	if (bM6DomainRandomized)
	{
		TSharedRef<FJsonObject> DomainConfig = MakeShared<FJsonObject>();
		DomainConfig->SetStringField(TEXT("version"), TEXT("domain_randomized_v4"));
		DomainConfig->SetStringField(TEXT("sample_source"), TEXT("frame_seed_xor_0x4D365244"));
		DomainConfig->SetStringField(TEXT("mask_policy"), TEXT("unchanged_exact_instance_id"));
		DomainConfig->SetStringField(TEXT("temporal_effects"), TEXT("disabled"));
		DomainConfig->SetArrayField(TEXT("white_temperature_kelvin_range"), {
			MakeShared<FJsonValueNumber>(4800.0), MakeShared<FJsonValueNumber>(7800.0) });
		DomainConfig->SetArrayField(TEXT("white_tint_range"), {
			MakeShared<FJsonValueNumber>(-0.08), MakeShared<FJsonValueNumber>(0.08) });
		DomainConfig->SetArrayField(TEXT("saturation_range"), {
			MakeShared<FJsonValueNumber>(0.82), MakeShared<FJsonValueNumber>(1.18) });
		DomainConfig->SetArrayField(TEXT("contrast_range"), {
			MakeShared<FJsonValueNumber>(0.90), MakeShared<FJsonValueNumber>(1.14) });
		DomainConfig->SetArrayField(TEXT("gamma_range"), {
			MakeShared<FJsonValueNumber>(0.94), MakeShared<FJsonValueNumber>(1.06) });
		DomainConfig->SetArrayField(TEXT("table_roughness_range"), {
			MakeShared<FJsonValueNumber>(0.45), MakeShared<FJsonValueNumber>(0.90) });
		DomainConfig->SetArrayField(TEXT("fill_hsv8_hue_range"), {
			MakeShared<FJsonValueNumber>(18), MakeShared<FJsonValueNumber>(225) });
		DomainConfig->SetArrayField(TEXT("fill_hsv8_saturation_range"), {
			MakeShared<FJsonValueNumber>(8), MakeShared<FJsonValueNumber>(30) });
		Root->SetObjectField(TEXT("domain_randomization_config"), DomainConfig);
	}

	TArray<TSharedPtr<FJsonValue>> ClassCatalog;
	TSet<int32> CatalogClassIds;
	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		if (CatalogClassIds.Contains(Entry.ClassId))
		{
			continue;
		}
		CatalogClassIds.Add(Entry.ClassId);
		TSharedRef<FJsonObject> Category = MakeShared<FJsonObject>();
		Category->SetNumberField(TEXT("id"), Entry.ClassId);
		Category->SetStringField(TEXT("name"), Entry.ClassName);
		ClassCatalog.Add(MakeShared<FJsonValueObject>(Category));
	}
	Root->SetArrayField(TEXT("class_catalog"), ClassCatalog);

	const FSWRandomizationConfig& Config = BatchRandomization;
	TSharedRef<FJsonObject> ConfigJson = MakeShared<FJsonObject>();
	ConfigJson->SetNumberField(TEXT("object_x_min_cm"), Config.ObjectXMinCm);
	ConfigJson->SetNumberField(TEXT("object_x_max_cm"), Config.ObjectXMaxCm);
	ConfigJson->SetNumberField(TEXT("object_y_min_cm"), Config.ObjectYMinCm);
	ConfigJson->SetNumberField(TEXT("object_y_max_cm"), Config.ObjectYMaxCm);
	ConfigJson->SetNumberField(TEXT("object_yaw_min_degrees"), Config.ObjectYawMinDegrees);
	ConfigJson->SetNumberField(TEXT("object_yaw_max_degrees"), Config.ObjectYawMaxDegrees);
	ConfigJson->SetNumberField(TEXT("camera_azimuth_min_degrees"), Config.CameraAzimuthMinDegrees);
	ConfigJson->SetNumberField(TEXT("camera_azimuth_max_degrees"), Config.CameraAzimuthMaxDegrees);
	ConfigJson->SetNumberField(TEXT("camera_distance_min_cm"), Config.CameraDistanceMinCm);
	ConfigJson->SetNumberField(TEXT("camera_distance_max_cm"), Config.CameraDistanceMaxCm);
	ConfigJson->SetNumberField(TEXT("camera_height_min_cm"), Config.CameraHeightMinCm);
	ConfigJson->SetNumberField(TEXT("camera_height_max_cm"), Config.CameraHeightMaxCm);
	ConfigJson->SetNumberField(TEXT("camera_target_height_min_cm"), Config.CameraTargetHeightMinCm);
	ConfigJson->SetNumberField(TEXT("camera_target_height_max_cm"), Config.CameraTargetHeightMaxCm);
	ConfigJson->SetNumberField(TEXT("camera_fov_min_degrees"), Config.CameraFovMinDegrees);
	ConfigJson->SetNumberField(TEXT("camera_fov_max_degrees"), Config.CameraFovMaxDegrees);
	ConfigJson->SetNumberField(TEXT("light_intensity_min"), Config.LightIntensityMin);
	ConfigJson->SetNumberField(TEXT("light_intensity_max"), Config.LightIntensityMax);
	ConfigJson->SetNumberField(TEXT("minimum_visible_pixels"), Config.MinimumVisiblePixels);
	ConfigJson->SetNumberField(TEXT("registered_object_count"), CaptureObjects.Num());
	ConfigJson->SetNumberField(TEXT("active_objects_per_frame"), CaptureObjects.Num() == 1 ? 1 : FMath::Min(3, CaptureObjects.Num()));
	Root->SetObjectField(TEXT("randomization_config"), ConfigJson);

	TArray<TSharedPtr<FJsonValue>> Frames;
	double TotalGenerationTimeMs = 0.0;
	for (const FSWBatchFrameResult& Result : FrameResults)
	{
		TSharedRef<FJsonObject> Frame = MakeShared<FJsonObject>();
		Frame->SetNumberField(TEXT("frame_index"), Result.FrameIndex);
		Frame->SetStringField(TEXT("frame_key"), FString::Printf(TEXT("frame_%06d"), Result.FrameIndex));
		Frame->SetNumberField(TEXT("frame_seed"), Result.FrameSeed);
		Frame->SetNumberField(TEXT("generation_time_ms"), Result.GenerationTimeMs);
		TotalGenerationTimeMs += Result.GenerationTimeMs;
		Frames.Add(MakeShared<FJsonValueObject>(Frame));
	}
	Root->SetArrayField(TEXT("frames"), Frames);
	Root->SetNumberField(TEXT("total_generation_time_ms"), TotalGenerationTimeMs);
	Root->SetNumberField(TEXT("mean_generation_time_ms"), FrameResults.IsEmpty() ? 0.0 : TotalGenerationTimeMs / FrameResults.Num());

	FString JsonText;
	const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&JsonText);
	const FString ManifestFilename = FPaths::Combine(OutputDirectory, TEXT("run_manifest.json"));
	if (!FJsonSerializer::Serialize(Root, Writer)
		|| !FFileHelper::SaveStringToFile(JsonText, *ManifestFilename, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM))
	{
		OutError = FString::Printf(TEXT("Run manifest save failed for %s"), *ManifestFilename);
		return false;
	}
	return true;
}

bool ASWCaptureRig::CaptureBatch(int32 BaseSeed, int32 FrameCount, const FString& OutputDirectory, FString& OutError)
{
	OutError.Reset();
	if (!ValidateBatchConfiguration(FrameCount, OutError))
	{
		return false;
	}

	const FString AbsoluteDirectory = FPaths::ConvertRelativePathToFull(OutputDirectory);
	const bool bM6DomainRandomized = IsM6DomainOutputDirectory(AbsoluteDirectory);
	if (bM6DomainRandomized && !IsM6DomainBaseSeed(BaseSeed))
	{
		OutError = TEXT("M6 domain renderer requires a paired M5 base seed "
			"(510001/520001/530001) and an output below "
			"Saved/SyntheticWorkbench/M6/domain_randomized_v4");
		return false;
	}

	UMeshComponent* DomainTableComponent = nullptr;
	UMaterialInterface* OriginalTableMaterial = nullptr;
	UMaterialInstanceDynamic* DomainTableMaterial = nullptr;
	if (bM6DomainRandomized)
	{
		for (TActorIterator<AActor> ActorIterator(GetWorld()); ActorIterator; ++ActorIterator)
		{
			AActor* Actor = *ActorIterator;
			bool bIsTable = Actor->GetName().StartsWith(TEXT("SW_M1_Table"));
#if WITH_EDITOR
			bIsTable = bIsTable || Actor->GetActorLabel() == TEXT("SW_M1_Table");
#endif
			if (!bIsTable)
			{
				continue;
			}
			DomainTableComponent = Actor->FindComponentByClass<UMeshComponent>();
			break;
		}
		if (!DomainTableComponent || DomainTableComponent->GetNumMaterials() < 1)
		{
			OutError = TEXT("M6 domain renderer could not find the SW_M1_Table material");
			return false;
		}
		OriginalTableMaterial = DomainTableComponent->GetMaterial(0);
		DomainTableMaterial = UMaterialInstanceDynamic::Create(OriginalTableMaterial, this);
		if (!DomainTableMaterial)
		{
			OutError = TEXT("M6 domain renderer could not create a transient table material instance");
			return false;
		}
		DomainTableComponent->SetMaterial(0, DomainTableMaterial);
	}
	TArray<FString> ExistingFrameFiles;
	IFileManager::Get().FindFiles(ExistingFrameFiles, *FPaths::Combine(AbsoluteDirectory, TEXT("frame_*")), true, false);
	if (!ExistingFrameFiles.IsEmpty())
	{
		OutError = FString::Printf(TEXT("Batch output already contains frame files: %s"), *AbsoluteDirectory);
		return false;
	}
	if (!IFileManager::Get().MakeDirectory(*AbsoluteDirectory, true))
	{
		OutError = FString::Printf(TEXT("Cannot create batch output directory: %s"), *AbsoluteDirectory);
		return false;
	}

	TArray<FTransform> OriginalObjectTransforms;
	TArray<bool> OriginalObjectHiddenStates;
	OriginalObjectTransforms.Reserve(CaptureObjects.Num());
	OriginalObjectHiddenStates.Reserve(CaptureObjects.Num());
	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		OriginalObjectTransforms.Add(Entry.Actor->GetActorTransform());
		OriginalObjectHiddenStates.Add(Entry.Actor->IsHidden());
	}
	const FTransform OriginalRigTransform = GetActorTransform();
	const float OriginalFov = HorizontalFovDegrees;
	const float OriginalLightIntensity = BatchLightActor->PointLightComponent->Intensity;
	const FLinearColor OriginalLightColor = BatchLightActor->PointLightComponent->GetLightColor();
	const FPostProcessSettings OriginalPostProcessSettings = RgbCapture->PostProcessSettings;
	const bool bOriginalDomainCaptureActive = GSWM6DomainCaptureActive;
	GSWM6DomainCaptureActive = bM6DomainRandomized;
	ON_SCOPE_EXIT
	{
		GSWM6DomainCaptureActive = bOriginalDomainCaptureActive;
		for (int32 ObjectIndex = 0; ObjectIndex < CaptureObjects.Num(); ++ObjectIndex)
		{
			CaptureObjects[ObjectIndex].Actor->SetActorTransform(
				OriginalObjectTransforms[ObjectIndex], false, nullptr, ETeleportType::TeleportPhysics);
			CaptureObjects[ObjectIndex].Actor->SetActorHiddenInGame(OriginalObjectHiddenStates[ObjectIndex]);
		}
		SetActorTransform(OriginalRigTransform, false, nullptr, ETeleportType::TeleportPhysics);
		HorizontalFovDegrees = OriginalFov;
		RgbCapture->FOVAngle = OriginalFov;
		MaskCapture->FOVAngle = OriginalFov;
		BatchLightActor->PointLightComponent->SetIntensity(OriginalLightIntensity);
		BatchLightActor->PointLightComponent->SetLightColor(OriginalLightColor, false);
		RgbCapture->PostProcessSettings = OriginalPostProcessSettings;
		if (DomainTableComponent && OriginalTableMaterial)
		{
			DomainTableComponent->SetMaterial(0, OriginalTableMaterial);
		}
	};

	TArray<FSWBatchFrameResult> FrameResults;
	FrameResults.Reserve(FrameCount);
	const FRotator RawBaseObjectRotation = OriginalObjectTransforms[0].Rotator();
	const FRotator StableBaseObjectRotation(
		static_cast<float>(QuantizeMetadataValue(RawBaseObjectRotation.Pitch)),
		static_cast<float>(QuantizeMetadataValue(RawBaseObjectRotation.Yaw)),
		static_cast<float>(QuantizeMetadataValue(RawBaseObjectRotation.Roll)));
	const float StableObjectZ = static_cast<float>(QuantizeMetadataValue(
		OriginalObjectTransforms[0].GetLocation().Z));
	for (int32 FrameIndex = 0; FrameIndex < FrameCount; ++FrameIndex)
	{
		const FSWFrameRandomizationSample Sample = SampleFrame(
			BaseSeed,
			FrameIndex,
			StableObjectZ,
			StableBaseObjectRotation);
		ApplyFrameSample(Sample);
		if (bM6DomainRandomized)
		{
			const FDomainRandomizationSample DomainSample = SampleM6Domain(Sample.FrameSeed);
			ApplyM6DomainPostProcess(*RgbCapture, DomainSample);
			BatchLightActor->PointLightComponent->SetLightColor(DomainSample.FillLightColor, false);
			DomainTableMaterial->SetScalarParameterValue(TEXT("Roughness"), DomainSample.TableRoughness);
			RgbCapture->MarkRenderStateDirty();
			BatchLightActor->PointLightComponent->MarkRenderStateDirty();
			DomainTableComponent->MarkRenderStateDirty();
		}

		const double StartSeconds = FPlatformTime::Seconds();
		if (!CaptureFrameIndexed(Sample.FrameSeed, FrameIndex, BaseSeed, AbsoluteDirectory, &Sample, OutError))
		{
			OutError = FString::Printf(TEXT("Frame %d failed: %s"), FrameIndex, *OutError);
			return false;
		}
		FSWBatchFrameResult& Result = FrameResults.AddDefaulted_GetRef();
		Result.FrameIndex = FrameIndex;
		Result.FrameSeed = Sample.FrameSeed;
		Result.GenerationTimeMs = (FPlatformTime::Seconds() - StartSeconds) * 1000.0;
	}

	if (!WriteRunManifest(BaseSeed, FrameCount, FrameResults, AbsoluteDirectory, OutError))
	{
		return false;
	}
	return true;
}

void ASWCaptureRig::GenerateBatchOnlyFromEditor()
{
	const FString OutputDirectory = ResolveBatchOutputDirectory(true);
	FString Error;
	if (!CaptureBatch(BatchBaseSeed, BatchFrameCount, OutputDirectory, Error))
	{
		SetBatchStatus(FString::Printf(TEXT("BATCH FAILED: %s"), *Error));
		return;
	}
	LastBatchOutputDirectory = OutputDirectory;
	SetBatchStatus(FString::Printf(TEXT("BATCH GENERATED frames=%d base_seed=%d: %s"), BatchFrameCount, BatchBaseSeed, *OutputDirectory));
}

void ASWCaptureRig::ValidateLastBatchFromEditor()
{
	const FString OutputDirectory = LastBatchOutputDirectory.IsEmpty()
		? ResolveBatchOutputDirectory(false)
		: LastBatchOutputDirectory;
	FString Summary;
	if (!RunExternalBatchValidator(OutputDirectory, Summary))
	{
		SetBatchStatus(Summary);
		return;
	}
	LastBatchOutputDirectory = OutputDirectory;
	SetBatchStatus(Summary);
}

void ASWCaptureRig::GenerateAndValidateBatchFromEditor()
{
	GenerateBatchOnlyFromEditor();
	if (!LastBatchStatus.StartsWith(TEXT("BATCH GENERATED")))
	{
		return;
	}
	ValidateLastBatchFromEditor();
}

void ASWCaptureRig::OpenLastBatchFolderFromEditor()
{
	const FString OutputDirectory = LastBatchOutputDirectory.IsEmpty()
		? ResolveBatchOutputDirectory(false)
		: LastBatchOutputDirectory;
	if (!IFileManager::Get().DirectoryExists(*OutputDirectory))
	{
		SetBatchStatus(FString::Printf(TEXT("Batch output folder does not exist yet: %s"), *OutputDirectory));
		return;
	}
	FPlatformProcess::ExploreFolder(*OutputDirectory);
	SetBatchStatus(FString::Printf(TEXT("OPENED: %s"), *OutputDirectory));
}

bool ASWCaptureRig::CaptureFrame(int32 Seed, const FString& OutputDirectory, FString& OutError)
{
	return CaptureFrameIndexed(Seed, 0, Seed, OutputDirectory, nullptr, OutError);
}

bool ASWCaptureRig::CaptureFrameIndexed(
	int32 Seed,
	int32 FrameIndex,
	int32 BaseSeed,
	const FString& OutputDirectory,
	const FSWFrameRandomizationSample* Sample,
	FString& OutError)
{
	OutError.Reset();
	if (!MaskBaseMaterial)
	{
		OutError = TEXT("MaskBaseMaterial is not assigned");
		return false;
	}
	UMaterialInterface* MaskTargetMaterial = LoadObject<UMaterialInterface>(
		nullptr,
		TEXT("/Game/SyntheticWorkbench/Materials/M_InstanceIdWhite.M_InstanceIdWhite"));
	UMaterialInterface* MaskOccluderMaterial = LoadObject<UMaterialInterface>(
		nullptr,
		TEXT("/Game/SyntheticWorkbench/Materials/M_InstanceIdBlack.M_InstanceIdBlack"));
	if (!MaskTargetMaterial || !MaskOccluderMaterial)
	{
		OutError = TEXT("Compiled target/occluder mask materials are missing");
		return false;
	}
	// The first mask capture after an Editor restart can otherwise use a black
	// fallback proxy even when the saved material graph is valid. Treat mask
	// shader readiness as the same explicit precondition as RGB readiness.
	MaskTargetMaterial->EnsureIsComplete();
	MaskOccluderMaterial->EnsureIsComplete();
	if (CaptureObjects.IsEmpty())
	{
		OutError = TEXT("CaptureObjects is empty");
		return false;
	}
	TSet<int32> RegisteredInstanceIds;
	int32 ActiveObjectCount = 0;
	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		if (!IsValid(Entry.Actor) || Entry.ClassId <= 0 || Entry.ClassName.IsEmpty()
			|| Entry.InstanceId <= 0 || Entry.InstanceId > 0xFFFFFF)
		{
			OutError = TEXT("Every capture object needs a valid actor, positive class ID, class name, and 24-bit instance ID");
			return false;
		}
		if (RegisteredInstanceIds.Contains(Entry.InstanceId))
		{
			OutError = FString::Printf(TEXT("Duplicate instance ID %d in CaptureObjects"), Entry.InstanceId);
			return false;
		}
		RegisteredInstanceIds.Add(Entry.InstanceId);
		ActiveObjectCount += Entry.Actor->IsHidden() ? 0 : 1;
	}
	if (ActiveObjectCount == 0)
	{
		OutError = TEXT("CaptureObjects contains no visible actors");
		return false;
	}
	if (!EnsureRenderTargets(OutError))
	{
		return false;
	}

	// Material shader completion alone does not prove that every mesh has published
	// both mask-material render proxies. On a cold Editor session the first few
	// recorded silhouettes could therefore use a different boundary rasterization
	// than later frames. Before frame zero, exercise every registered mesh in both
	// roles (white target and black depth occluder) with a fixed number of discarded
	// passes. This makes the first saved mask start from the same explicit renderer
	// state as every later mask, independent of prior captures in the Editor.
	if (FrameIndex == 0)
	{
		TArray<bool> WarmupOriginalHiddenStates;
		TArray<FMaterialRestoreEntry> WarmupRestoreEntries;
		WarmupOriginalHiddenStates.Reserve(CaptureObjects.Num());
		ON_SCOPE_EXIT
		{
			for (const FMaterialRestoreEntry& Restore : WarmupRestoreEntries)
			{
				if (!Restore.Component)
				{
					continue;
				}
				for (int32 MaterialIndex = 0; MaterialIndex < Restore.Materials.Num(); ++MaterialIndex)
				{
					Restore.Component->SetMaterial(MaterialIndex, Restore.Materials[MaterialIndex]);
				}
				Restore.Component->MarkRenderStateDirty();
			}
			for (int32 ObjectIndex = 0; ObjectIndex < CaptureObjects.Num(); ++ObjectIndex)
			{
				CaptureObjects[ObjectIndex].Actor->SetActorHiddenInGame(WarmupOriginalHiddenStates[ObjectIndex]);
			}
			MaskCapture->ShowOnlyActors.Reset();
			FlushRenderingCommands();
		};

		for (const FSWCaptureObject& Entry : CaptureObjects)
		{
			WarmupOriginalHiddenStates.Add(Entry.Actor->IsHidden());
			Entry.Actor->SetActorHiddenInGame(false);
			MaskCapture->ShowOnlyActors.Add(Entry.Actor);
			TArray<UMeshComponent*> Components;
			Entry.Actor->GetComponents<UMeshComponent>(Components);
			for (UMeshComponent* Component : Components)
			{
				if (!IsValid(Component))
				{
					continue;
				}
				FMaterialRestoreEntry& Restore = WarmupRestoreEntries.AddDefaulted_GetRef();
				Restore.Component = Component;
				for (int32 MaterialIndex = 0; MaterialIndex < Component->GetNumMaterials(); ++MaterialIndex)
				{
					Restore.Materials.Add(Component->GetMaterial(MaterialIndex));
				}
			}
		}

		for (int32 WarmupCycle = 0; WarmupCycle < MaskProxyWarmupCycles; ++WarmupCycle)
		{
			for (const FSWCaptureObject& TargetEntry : CaptureObjects)
			{
				MaskCapture->ShowOnlyActors.Reset();
				for (const FSWCaptureObject& VisibleEntry : CaptureObjects)
				{
					MaskCapture->ShowOnlyActors.Add(VisibleEntry.Actor);
					TArray<UMeshComponent*> Components;
					VisibleEntry.Actor->GetComponents<UMeshComponent>(Components);
					for (UMeshComponent* Component : Components)
					{
						UMaterialInterface* WarmupMaterial = VisibleEntry.InstanceId == TargetEntry.InstanceId
							? MaskTargetMaterial
							: MaskOccluderMaterial;
						for (int32 MaterialIndex = 0; MaterialIndex < Component->GetNumMaterials(); ++MaterialIndex)
						{
							Component->SetMaterial(MaterialIndex, WarmupMaterial);
						}
						Component->MarkRenderStateDirty();
					}
				}
				FlushRenderingCommands();
				MaskCapture->bCameraCutThisFrame = true;
				MaskCapture->CaptureScene();
				FlushRenderingCommands();

				MaskCapture->ShowOnlyActors.Reset();
				MaskCapture->ShowOnlyActors.Add(TargetEntry.Actor);
				MaskCapture->bCameraCutThisFrame = true;
				MaskCapture->CaptureScene();
				FlushRenderingCommands();
			}
		}
	}

	const FString AbsoluteDirectory = FPaths::ConvertRelativePathToFull(OutputDirectory);
	if (!IFileManager::Get().MakeDirectory(*AbsoluteDirectory, true))
	{
		OutError = FString::Printf(TEXT("Cannot create output directory: %s"), *AbsoluteDirectory);
		return false;
	}

	const FString FrameStem = FString::Printf(TEXT("frame_%06d"), FrameIndex);
	const FString RgbFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT("_rgb.png"));
	const FString MaskFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT("_mask.png"));
	const FString MetadataFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT(".json"));
	const FString VisibilityFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT("_visibility.json"));

	// Force every visible scene mesh material toward full residency before the recorded
	// pass. Background assets are part of RGB too: warming only labeled objects allowed
	// the workbench material to render through its grey fallback proxy after a cold load.
	for (TActorIterator<AActor> ActorIt(GetWorld()); ActorIt; ++ActorIt)
	{
		AActor* SceneActor = *ActorIt;
		if (!IsValid(SceneActor) || SceneActor->IsHidden())
		{
			continue;
		}
		TArray<UMeshComponent*> Components;
		SceneActor->GetComponents<UMeshComponent>(Components);
		for (UMeshComponent* Component : Components)
		{
			if (!IsValid(Component) || !Component->IsVisible())
			{
				continue;
			}
			Component->MarkRenderStateDirty();
			for (int32 MaterialIndex = 0; MaterialIndex < Component->GetNumMaterials(); ++MaterialIndex)
			{
				if (UMaterialInterface* Material = Component->GetMaterial(MaterialIndex))
				{
					Material->EnsureIsComplete();
					Material->SetForceMipLevelsToBeResident(false, false, 30.0f);
				}
			}
		}
	}

	// Pass 1 creates render proxies and contributes streaming views.
	RgbCapture->bCameraCutThisFrame = true;
	RgbCapture->CaptureScene();
	FlushRenderingCommands();
	const int32 ResourcesStillInFlight = IStreamingManager::Get().StreamAllResources(5.0f);
	if (ResourcesStillInFlight > 0)
	{
		OutError = FString::Printf(TEXT("RGB capture aborted: %d render resources still streaming after 5 seconds"), ResourcesStillInFlight);
		return false;
	}
	// Pass 2 uploads the now-resident resources. Only pass 3 is recorded.
	RgbCapture->bCameraCutThisFrame = true;
	RgbCapture->CaptureScene();
	FlushRenderingCommands();
	RgbCapture->bCameraCutThisFrame = true;
	RgbCapture->CaptureScene();
	if (!SaveRenderTarget(RgbTarget, RgbFilename, OutError))
	{
		return false;
	}

	FImage CompositeMask;
	CompositeMask.Init(ImageWidth, ImageHeight, ERawImageFormat::BGRA8, EGammaSpace::sRGB);
	for (FColor& Pixel : CompositeMask.AsBGRA8())
	{
		Pixel = FColor::Black;
	}
	TArray<FInstanceVisibilityMeasurement> VisibilityMeasurements;

	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		if (Entry.Actor->IsHidden())
		{
			continue;
		}
		MaskCapture->ShowOnlyActors.Reset();
		for (const FSWCaptureObject& VisibleEntry : CaptureObjects)
		{
			if (!VisibleEntry.Actor->IsHidden())
			{
				MaskCapture->ShowOnlyActors.Add(VisibleEntry.Actor);
			}
		}
		TArray<FMaterialRestoreEntry> RestoreEntries;
		ON_SCOPE_EXIT
		{
			for (const FMaterialRestoreEntry& Restore : RestoreEntries)
			{
				if (!Restore.Component)
				{
					continue;
				}
				for (int32 MaterialIndex = 0; MaterialIndex < Restore.Materials.Num(); ++MaterialIndex)
				{
					Restore.Component->SetMaterial(MaterialIndex, Restore.Materials[MaterialIndex]);
				}
				Restore.Component->MarkRenderStateDirty();
			}
			MaskCapture->ShowOnlyActors.Reset();
		};
		for (const FSWCaptureObject& VisibleEntry : CaptureObjects)
		{
			if (VisibleEntry.Actor->IsHidden())
			{
				continue;
			}
			TArray<UMeshComponent*> Components;
			VisibleEntry.Actor->GetComponents<UMeshComponent>(Components);
			for (UMeshComponent* Component : Components)
			{
				FMaterialRestoreEntry& Restore = RestoreEntries.AddDefaulted_GetRef();
				Restore.Component = Component;
				UMaterialInterface* MaskMaterial =
					VisibleEntry.InstanceId == Entry.InstanceId ? MaskTargetMaterial : MaskOccluderMaterial;
				for (int32 MaterialIndex = 0; MaterialIndex < Component->GetNumMaterials(); ++MaterialIndex)
				{
					Restore.Materials.Add(Component->GetMaterial(MaterialIndex));
					Component->SetMaterial(MaterialIndex, MaskMaterial);
				}
				Component->MarkRenderStateDirty();
			}
		}

		// Publish every target/occluder material proxy before enqueuing this pass.
		// A post-capture flush alone waits for the GPU, but does not guarantee that
		// deferred component proxy recreation preceded the scene-capture command.
		FlushRenderingCommands();
		MaskCapture->bCameraCutThisFrame = true;
		MaskCapture->CaptureScene();
		// CaptureScene only enqueues render-thread work. Keep this pass's material
		// assignments alive until the target has actually been rendered; otherwise
		// a later pass can overwrite the state before GPU readback and every object
		// mask collapses to the final instance in the loop.
		FlushRenderingCommands();
		FImage ObjectMask;
		const bool bReadbackSucceeded = FImageUtils::GetRenderTargetImage(MaskTarget, ObjectMask);
		if (!bReadbackSucceeded)
		{
			OutError = FString::Printf(TEXT("Mask readback failed for instance %d"), Entry.InstanceId);
			return false;
		}
		if (ObjectMask.Format != ERawImageFormat::BGRA8)
		{
			ObjectMask.ChangeFormat(ERawImageFormat::BGRA8, EGammaSpace::sRGB);
		}
		// Render the target alone with the same camera/material policy. This amodal
		// silhouette is not stored as another mask; only its pixel count is recorded.
		// Comparing it to visible support gives an auditable occlusion fraction.
		MaskCapture->ShowOnlyActors.Reset();
		MaskCapture->ShowOnlyActors.Add(Entry.Actor);
		MaskCapture->bCameraCutThisFrame = true;
		MaskCapture->CaptureScene();
		FlushRenderingCommands();
		FImage AmodalMask;
		if (!FImageUtils::GetRenderTargetImage(MaskTarget, AmodalMask))
		{
			OutError = FString::Printf(TEXT("Amodal mask readback failed for instance %d"), Entry.InstanceId);
			return false;
		}
		if (AmodalMask.Format != ERawImageFormat::BGRA8)
		{
			AmodalMask.ChangeFormat(ERawImageFormat::BGRA8, EGammaSpace::sRGB);
		}
		uint8 SilhouettePeakValue = 0;
		for (const FColor& Pixel : AmodalMask.AsBGRA8())
		{
			SilhouettePeakValue = FMath::Max(
				SilhouettePeakValue,
				FMath::Max3(Pixel.R, Pixel.G, Pixel.B));
		}
		if (SilhouettePeakValue == 0)
		{
			OutError = FString::Printf(TEXT("Amodal silhouette is black for instance %d"), Entry.InstanceId);
			return false;
		}
		const uint8 SilhouetteThresholdValue = static_cast<uint8>(
			FMath::Max(1, (static_cast<int32>(SilhouettePeakValue) + 1) / 2));
		int64 AmodalPixelCount = 0;
		for (const FColor& Pixel : AmodalMask.AsBGRA8())
		{
			AmodalPixelCount += FMath::Max3(Pixel.R, Pixel.G, Pixel.B) >= SilhouetteThresholdValue ? 1 : 0;
		}

		const uint32 Id = static_cast<uint32>(Entry.InstanceId);
		const FColor IdColor(Id & 0xFF, (Id >> 8) & 0xFF, (Id >> 16) & 0xFF, 255);
		TArrayView64<const FColor> SourcePixels = ObjectMask.AsBGRA8();
		TArrayView64<FColor> DestinationPixels = CompositeMask.AsBGRA8();
		int64 VisiblePixelCount = 0;
		for (int64 PixelIndex = 0; PixelIndex < SourcePixels.Num(); ++PixelIndex)
		{
			const FColor& Source = SourcePixels[PixelIndex];
			if (FMath::Max3(Source.R, Source.G, Source.B) >= SilhouetteThresholdValue)
			{
				DestinationPixels[PixelIndex] = IdColor;
				++VisiblePixelCount;
			}
		}
		if (VisiblePixelCount > AmodalPixelCount)
		{
			OutError = FString::Printf(
				TEXT("Visibility invariant failed for instance %d: visible=%lld amodal=%lld"),
				Entry.InstanceId,
				VisiblePixelCount,
				AmodalPixelCount);
			return false;
		}
		FInstanceVisibilityMeasurement& Measurement = VisibilityMeasurements.AddDefaulted_GetRef();
		Measurement.InstanceId = Entry.InstanceId;
		Measurement.ClassId = Entry.ClassId;
		Measurement.ClassName = Entry.ClassName;
		Measurement.VisiblePixelCount = VisiblePixelCount;
		Measurement.AmodalPixelCount = AmodalPixelCount;
		Measurement.SilhouettePeakValue = SilhouettePeakValue;
		Measurement.SilhouetteThresholdValue = SilhouetteThresholdValue;

	}

	if (!FImageUtils::SaveImageByExtension(*MaskFilename, CompositeMask, 0))
	{
		OutError = FString::Printf(TEXT("PNG save failed for %s"), *MaskFilename);
		return false;
	}

	TSharedRef<FJsonObject> VisibilityRoot = MakeShared<FJsonObject>();
	VisibilityRoot->SetNumberField(TEXT("schema_version"), 1);
	VisibilityRoot->SetStringField(TEXT("frame_key"), FrameStem);
	VisibilityRoot->SetStringField(TEXT("placement_profile"), GetOcclusionProfileName(Sample, FrameIndex));
	TArray<TSharedPtr<FJsonValue>> VisibilityInstances;
	for (const FInstanceVisibilityMeasurement& Measurement : VisibilityMeasurements)
	{
		TSharedRef<FJsonObject> InstanceJson = MakeShared<FJsonObject>();
		InstanceJson->SetNumberField(TEXT("instance_id"), Measurement.InstanceId);
		InstanceJson->SetNumberField(TEXT("class_id"), Measurement.ClassId);
		InstanceJson->SetStringField(TEXT("class_name"), Measurement.ClassName);
		InstanceJson->SetNumberField(TEXT("visible_pixel_count"), static_cast<double>(Measurement.VisiblePixelCount));
		InstanceJson->SetNumberField(TEXT("amodal_pixel_count"), static_cast<double>(Measurement.AmodalPixelCount));
		InstanceJson->SetNumberField(TEXT("silhouette_peak_value"), Measurement.SilhouettePeakValue);
		InstanceJson->SetNumberField(TEXT("silhouette_threshold_value"), Measurement.SilhouetteThresholdValue);
		const double VisibleFraction = Measurement.AmodalPixelCount > 0
			? static_cast<double>(Measurement.VisiblePixelCount) / static_cast<double>(Measurement.AmodalPixelCount)
			: 0.0;
		InstanceJson->SetNumberField(TEXT("visible_fraction"), VisibleFraction);
		InstanceJson->SetNumberField(TEXT("occlusion_fraction"), 1.0 - VisibleFraction);
		VisibilityInstances.Add(MakeShared<FJsonValueObject>(InstanceJson));
	}
	VisibilityRoot->SetArrayField(TEXT("instances"), VisibilityInstances);
	FString VisibilityText;
	const TSharedRef<TJsonWriter<>> VisibilityWriter = TJsonWriterFactory<>::Create(&VisibilityText);
	if (!FJsonSerializer::Serialize(VisibilityRoot, VisibilityWriter)
		|| !FFileHelper::SaveStringToFile(VisibilityText, *VisibilityFilename))
	{
		OutError = FString::Printf(TEXT("Visibility JSON save failed for %s"), *VisibilityFilename);
		return false;
	}

	if (!WriteMetadata(Seed, FrameIndex, BaseSeed, Sample, MetadataFilename, OutError))
	{
		return false;
	}

	UE_LOG(LogTemp, Display, TEXT("SyntheticWorkbench CAPTURED frame=%d seed=%d rgb=%s mask=%s metadata=%s"), FrameIndex, Seed, *RgbFilename, *MaskFilename, *MetadataFilename);
	return true;
}

bool ASWCaptureRig::WriteMetadata(
	int32 Seed,
	int32 FrameIndex,
	int32 BaseSeed,
	const FSWFrameRandomizationSample* Sample,
	const FString& Filename,
	FString& OutError) const
{
	const float RecordedFovDegrees = Sample ? Sample->CameraFovDegrees : HorizontalFovDegrees;
	const FVector RecordedCameraLocation = Sample ? Sample->CameraLocation : GetActorLocation();
	const FRotator RecordedCameraRotation = Sample ? Sample->CameraRotation : GetActorRotation();
	const bool bM6DomainRandomized = Sample && GSWM6DomainCaptureActive;
	const FDomainRandomizationSample DomainSample = SampleM6Domain(Seed);
	const double FovRadians = FMath::DegreesToRadians(static_cast<double>(RecordedFovDegrees));
	const double Fx = static_cast<double>(ImageWidth) / (2.0 * FMath::Tan(FovRadians * 0.5));
	const double Fy = Fx;

	TSharedRef<FJsonObject> Root = MakeShared<FJsonObject>();
	Root->SetNumberField(TEXT("schema_version"), 2);
	Root->SetStringField(TEXT("frame_key"), FString::Printf(TEXT("frame_%06d"), FrameIndex));
	Root->SetNumberField(TEXT("frame_index"), FrameIndex);
	Root->SetNumberField(TEXT("base_seed"), BaseSeed);
	Root->SetNumberField(TEXT("seed"), Seed);
	Root->SetNumberField(TEXT("width"), ImageWidth);
	Root->SetNumberField(TEXT("height"), ImageHeight);
	Root->SetStringField(TEXT("coordinate_system"), TEXT("Unreal left-handed: X forward, Y right, Z up; centimetres"));

	TSharedRef<FJsonObject> Camera = MakeShared<FJsonObject>();
	Camera->SetNumberField(TEXT("horizontal_fov_degrees"), RecordedFovDegrees);
	Camera->SetNumberField(TEXT("fx"), Fx);
	Camera->SetNumberField(TEXT("fy"), Fy);
	Camera->SetNumberField(TEXT("cx"), (ImageWidth - 1) * 0.5);
	Camera->SetNumberField(TEXT("cy"), (ImageHeight - 1) * 0.5);
	Camera->SetArrayField(TEXT("location_cm"), VectorToJson(RecordedCameraLocation));
	Camera->SetArrayField(TEXT("rotation_pitch_yaw_roll_degrees"), RotatorToJson(RecordedCameraRotation));
	Root->SetObjectField(TEXT("camera"), Camera);

	TSharedRef<FJsonObject> Rendering = MakeShared<FJsonObject>();
	Rendering->SetStringField(TEXT("renderer_variant"), bM6DomainRandomized
		? TEXT("domain_randomized_v4")
		: TEXT("narrow_v1"));
	Rendering->SetStringField(TEXT("capture_source"), TEXT("FinalColorLDR"));
	Rendering->SetStringField(TEXT("antialiasing"), TEXT("2x_SSAA_CubicMitchell"));
	Rendering->SetBoolField(TEXT("native_target_resolution"), false);
	Rendering->SetNumberField(TEXT("internal_render_width"), ImageWidth * RgbSupersampleFactor);
	Rendering->SetNumberField(TEXT("internal_render_height"), ImageHeight * RgbSupersampleFactor);
	Rendering->SetNumberField(TEXT("supersample_factor"), RgbSupersampleFactor);
	Rendering->SetBoolField(TEXT("temporal_accumulation"), false);
	Rendering->SetStringField(TEXT("exposure_mode"), TEXT("manual"));
	Rendering->SetNumberField(TEXT("exposure_compensation_ev"), 0.0);
	Rendering->SetBoolField(TEXT("motion_blur"), false);
	Rendering->SetBoolField(TEXT("depth_of_field"), false);
	Rendering->SetBoolField(TEXT("bloom"), false);
	Rendering->SetBoolField(TEXT("megalights"), false);
	Rendering->SetStringField(TEXT("dynamic_global_illumination"), TEXT("none"));
	Rendering->SetStringField(TEXT("reflection_method"), TEXT("none"));
	Rendering->SetNumberField(TEXT("ambient_occlusion_intensity"), 0.0);
	Rendering->SetNumberField(TEXT("unrecorded_warmup_passes"), 2);
	Rendering->SetStringField(TEXT("mask_proxy_warmup_policy"),
		TEXT("frame_zero_all_registered_target_and_occluder_roles"));
	Rendering->SetNumberField(TEXT("mask_proxy_warmup_cycles"), MaskProxyWarmupCycles);
	Rendering->SetNumberField(TEXT("streaming_timeout_seconds"), 5.0);
	if (bM6DomainRandomized)
	{
		Rendering->SetStringField(TEXT("photometric_parameter_source"), TEXT("randomization.domain"));
	}
	Root->SetObjectField(TEXT("rendering"), Rendering);

	TArray<TSharedPtr<FJsonValue>> Objects;
	for (int32 ObjectIndex = 0; ObjectIndex < CaptureObjects.Num(); ++ObjectIndex)
	{
		const FSWCaptureObject& Entry = CaptureObjects[ObjectIndex];
		if (!IsValid(Entry.Actor) || Entry.Actor->IsHidden())
		{
			continue;
		}
		TSharedRef<FJsonObject> Object = MakeShared<FJsonObject>();
		Object->SetNumberField(TEXT("class_id"), Entry.ClassId);
		Object->SetNumberField(TEXT("instance_id"), Entry.InstanceId);
		Object->SetStringField(TEXT("class_name"), Entry.ClassName);
		Object->SetStringField(TEXT("actor_name"), Entry.Actor->GetName());
		Object->SetArrayField(TEXT("location_cm"), VectorToJson(Entry.Actor->GetActorLocation()));
		Object->SetArrayField(TEXT("rotation_pitch_yaw_roll_degrees"), RotatorToJson(Entry.Actor->GetActorRotation()));
		Object->SetArrayField(TEXT("scale"), VectorToJson(Entry.Actor->GetActorScale3D()));
		Objects.Add(MakeShared<FJsonValueObject>(Object));
	}
	Root->SetArrayField(TEXT("objects"), Objects);
	TSharedRef<FJsonObject> Randomization = MakeShared<FJsonObject>();
	Randomization->SetBoolField(TEXT("enabled"), Sample != nullptr);
	if (Sample)
	{
		Randomization->SetNumberField(TEXT("base_seed"), BaseSeed);
		Randomization->SetNumberField(TEXT("frame_index"), Sample->FrameIndex);
		Randomization->SetNumberField(TEXT("frame_seed"), Sample->FrameSeed);

		TSharedRef<FJsonObject> ObjectSample = MakeShared<FJsonObject>();
		ObjectSample->SetNumberField(TEXT("x_cm"), Sample->ObjectLocation.X);
		ObjectSample->SetNumberField(TEXT("y_cm"), Sample->ObjectLocation.Y);
		ObjectSample->SetNumberField(TEXT("yaw_degrees"), Sample->ObjectRotation.Yaw);
		Randomization->SetObjectField(TEXT("object"), ObjectSample);

		TArray<TSharedPtr<FJsonValue>> ObjectSamples;
		for (const FSWCaptureObject& Entry : CaptureObjects)
		{
			if (!IsValid(Entry.Actor) || Entry.Actor->IsHidden())
			{
				continue;
			}
			TSharedRef<FJsonObject> ActiveObject = MakeShared<FJsonObject>();
			ActiveObject->SetNumberField(TEXT("class_id"), Entry.ClassId);
			ActiveObject->SetNumberField(TEXT("instance_id"), Entry.InstanceId);
			ActiveObject->SetArrayField(TEXT("location_cm"), VectorToJson(Entry.Actor->GetActorLocation()));
			ActiveObject->SetArrayField(TEXT("rotation_pitch_yaw_roll_degrees"), RotatorToJson(Entry.Actor->GetActorRotation()));
			ObjectSamples.Add(MakeShared<FJsonValueObject>(ActiveObject));
		}
		Randomization->SetArrayField(TEXT("objects"), ObjectSamples);

		TSharedRef<FJsonObject> CameraSample = MakeShared<FJsonObject>();
		CameraSample->SetNumberField(TEXT("azimuth_degrees"), Sample->CameraAzimuthDegrees);
		CameraSample->SetNumberField(TEXT("distance_cm"), Sample->CameraDistanceCm);
		CameraSample->SetNumberField(TEXT("height_cm"), Sample->CameraHeightCm);
		CameraSample->SetNumberField(TEXT("target_height_cm"), Sample->CameraTargetHeightCm);
		CameraSample->SetNumberField(TEXT("horizontal_fov_degrees"), Sample->CameraFovDegrees);
		Randomization->SetObjectField(TEXT("camera"), CameraSample);

		TSharedRef<FJsonObject> LightSample = MakeShared<FJsonObject>();
		LightSample->SetNumberField(TEXT("intensity"), Sample->LightIntensity);
		if (bM6DomainRandomized)
		{
			LightSample->SetArrayField(TEXT("rgb_linear"), {
				MakeShared<FJsonValueNumber>(QuantizeMetadataValue(DomainSample.FillLightColor.R)),
				MakeShared<FJsonValueNumber>(QuantizeMetadataValue(DomainSample.FillLightColor.G)),
				MakeShared<FJsonValueNumber>(QuantizeMetadataValue(DomainSample.FillLightColor.B)) });
			Randomization->SetObjectField(TEXT("domain"), DomainSampleToJson(DomainSample));
		}
		Randomization->SetObjectField(TEXT("light"), LightSample);
	}
	Root->SetObjectField(TEXT("randomization"), Randomization);

	FString JsonText;
	const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&JsonText);
	if (!FJsonSerializer::Serialize(Root, Writer) || !FFileHelper::SaveStringToFile(JsonText, *Filename, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM))
	{
		OutError = FString::Printf(TEXT("Metadata save failed for %s"), *Filename);
		return false;
	}
	return true;
}

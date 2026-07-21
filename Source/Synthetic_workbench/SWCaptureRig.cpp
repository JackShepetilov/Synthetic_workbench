#include "SWCaptureRig.h"

#include "Components/MeshComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/SceneComponent.h"
#include "ContentStreaming.h"
#include "Engine/Scene.h"
#include "Engine/TextureRenderTarget2D.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformProcess.h"
#include "ImageCore.h"
#include "ImageUtils.h"
#include "Json.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialInterface.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "RenderingThread.h"

#if WITH_EDITOR
#include "Editor.h"
#include "LevelEditorSubsystem.h"
#include "Subsystems/UnrealEditorSubsystem.h"
#endif

namespace
{
	constexpr int32 RgbSupersampleFactor = 2;

	struct FMaterialRestoreEntry
	{
		TObjectPtr<UMeshComponent> Component;
		TArray<TObjectPtr<UMaterialInterface>> Materials;
	};

	TArray<TSharedPtr<FJsonValue>> VectorToJson(const FVector& Value)
	{
		return { MakeShared<FJsonValueNumber>(Value.X), MakeShared<FJsonValueNumber>(Value.Y), MakeShared<FJsonValueNumber>(Value.Z) };
	}

	TArray<TSharedPtr<FJsonValue>> RotatorToJson(const FRotator& Value)
	{
		return { MakeShared<FJsonValueNumber>(Value.Pitch), MakeShared<FJsonValueNumber>(Value.Yaw), MakeShared<FJsonValueNumber>(Value.Roll) };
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

FString ASWCaptureRig::ResolveOperatorOutputDirectory(bool bForNewCapture) const
{
	FString Resolved = OperatorOutputDirectory.TrimStartAndEnd();
	if (Resolved.IsEmpty())
	{
		Resolved = TEXT("Saved/SyntheticWorkbench/Manual/shot_001");
	}
	if (FPaths::IsRelative(Resolved))
	{
		Resolved = FPaths::Combine(FPaths::ProjectDir(), Resolved);
	}
	Resolved = FPaths::ConvertRelativePathToFull(Resolved);
	FPaths::NormalizeDirectoryName(Resolved);

	if (!bForNewCapture || !bCreateNewShotDirectory || !IFileManager::Get().DirectoryExists(*Resolved))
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

bool ASWCaptureRig::CaptureFrame(int32 Seed, const FString& OutputDirectory, FString& OutError)
{
	OutError.Reset();
	if (!MaskBaseMaterial)
	{
		OutError = TEXT("MaskBaseMaterial is not assigned");
		return false;
	}
	if (CaptureObjects.IsEmpty())
	{
		OutError = TEXT("CaptureObjects is empty");
		return false;
	}
	if (!EnsureRenderTargets(OutError))
	{
		return false;
	}

	const FString AbsoluteDirectory = FPaths::ConvertRelativePathToFull(OutputDirectory);
	if (!IFileManager::Get().MakeDirectory(*AbsoluteDirectory, true))
	{
		OutError = FString::Printf(TEXT("Cannot create output directory: %s"), *AbsoluteDirectory);
		return false;
	}

	const FString FrameStem = FString::Printf(TEXT("frame_%06d"), 0);
	const FString RgbFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT("_rgb.png"));
	const FString MaskFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT("_mask.png"));
	const FString MetadataFilename = FPaths::Combine(AbsoluteDirectory, FrameStem + TEXT(".json"));

	// Force the registered object's material textures toward full residency before the
	// recorded pass. This avoids silently saving a grey proxy or a missing cold-load mesh.
	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		TArray<UMeshComponent*> Components;
		Entry.Actor->GetComponents<UMeshComponent>(Components);
		for (UMeshComponent* Component : Components)
		{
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
	RgbCapture->CaptureScene();
	FlushRenderingCommands();
	const int32 ResourcesStillInFlight = IStreamingManager::Get().StreamAllResources(5.0f);
	if (ResourcesStillInFlight > 0)
	{
		OutError = FString::Printf(TEXT("RGB capture aborted: %d render resources still streaming after 5 seconds"), ResourcesStillInFlight);
		return false;
	}
	// Pass 2 uploads the now-resident resources. Only pass 3 is recorded.
	RgbCapture->CaptureScene();
	FlushRenderingCommands();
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

	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
		if (!IsValid(Entry.Actor) || Entry.InstanceId <= 0 || Entry.InstanceId > 0xFFFFFF)
		{
			OutError = TEXT("Every capture object needs a valid actor and instance ID in [1, 16777215]");
			return false;
		}
		MaskCapture->ShowOnlyActors.Reset();
		MaskCapture->ShowOnlyActors.Add(Entry.Actor);
		TArray<FMaterialRestoreEntry> RestoreEntries;
		TArray<UMeshComponent*> Components;
		Entry.Actor->GetComponents<UMeshComponent>(Components);
		for (UMeshComponent* Component : Components)
		{
			FMaterialRestoreEntry& Restore = RestoreEntries.AddDefaulted_GetRef();
			Restore.Component = Component;
			UMaterialInstanceDynamic* MaskMaterial = UMaterialInstanceDynamic::Create(MaskBaseMaterial, this);
			MaskMaterial->SetVectorParameterValue(TEXT("InstanceColor"), FLinearColor::White);
			for (int32 MaterialIndex = 0; MaterialIndex < Component->GetNumMaterials(); ++MaterialIndex)
			{
				Restore.Materials.Add(Component->GetMaterial(MaterialIndex));
				Component->SetMaterial(MaterialIndex, MaskMaterial);
			}
		}

		MaskCapture->CaptureScene();
		FImage ObjectMask;
		if (!FImageUtils::GetRenderTargetImage(MaskTarget, ObjectMask))
		{
			OutError = FString::Printf(TEXT("Mask readback failed for instance %d"), Entry.InstanceId);
			return false;
		}
		if (ObjectMask.Format != ERawImageFormat::BGRA8)
		{
			ObjectMask.ChangeFormat(ERawImageFormat::BGRA8, EGammaSpace::sRGB);
		}
		const uint32 Id = static_cast<uint32>(Entry.InstanceId);
		const FColor IdColor(Id & 0xFF, (Id >> 8) & 0xFF, (Id >> 16) & 0xFF, 255);
		TArrayView64<const FColor> SourcePixels = ObjectMask.AsBGRA8();
		TArrayView64<FColor> DestinationPixels = CompositeMask.AsBGRA8();
		for (int64 PixelIndex = 0; PixelIndex < SourcePixels.Num(); ++PixelIndex)
		{
			const FColor& Source = SourcePixels[PixelIndex];
			if (FMath::Max3(Source.R, Source.G, Source.B) > 8)
			{
				DestinationPixels[PixelIndex] = IdColor;
			}
		}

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
		}
	}

	if (!FImageUtils::SaveImageByExtension(*MaskFilename, CompositeMask, 0))
	{
		OutError = FString::Printf(TEXT("PNG save failed for %s"), *MaskFilename);
		return false;
	}

	if (!WriteMetadata(Seed, MetadataFilename, OutError))
	{
		return false;
	}

	UE_LOG(LogTemp, Display, TEXT("SyntheticWorkbench CAPTURED seed=%d rgb=%s mask=%s metadata=%s"), Seed, *RgbFilename, *MaskFilename, *MetadataFilename);
	return true;
}

bool ASWCaptureRig::WriteMetadata(int32 Seed, const FString& Filename, FString& OutError) const
{
	const double FovRadians = FMath::DegreesToRadians(static_cast<double>(HorizontalFovDegrees));
	const double Fx = static_cast<double>(ImageWidth) / (2.0 * FMath::Tan(FovRadians * 0.5));
	const double Fy = Fx;

	TSharedRef<FJsonObject> Root = MakeShared<FJsonObject>();
	Root->SetNumberField(TEXT("schema_version"), 1);
	Root->SetStringField(TEXT("frame_key"), TEXT("frame_000000"));
	Root->SetNumberField(TEXT("seed"), Seed);
	Root->SetNumberField(TEXT("width"), ImageWidth);
	Root->SetNumberField(TEXT("height"), ImageHeight);
	Root->SetStringField(TEXT("coordinate_system"), TEXT("Unreal left-handed: X forward, Y right, Z up; centimetres"));

	TSharedRef<FJsonObject> Camera = MakeShared<FJsonObject>();
	Camera->SetNumberField(TEXT("horizontal_fov_degrees"), HorizontalFovDegrees);
	Camera->SetNumberField(TEXT("fx"), Fx);
	Camera->SetNumberField(TEXT("fy"), Fy);
	Camera->SetNumberField(TEXT("cx"), (ImageWidth - 1) * 0.5);
	Camera->SetNumberField(TEXT("cy"), (ImageHeight - 1) * 0.5);
	Camera->SetArrayField(TEXT("location_cm"), VectorToJson(GetActorLocation()));
	Camera->SetArrayField(TEXT("rotation_pitch_yaw_roll_degrees"), RotatorToJson(GetActorRotation()));
	Root->SetObjectField(TEXT("camera"), Camera);

	TSharedRef<FJsonObject> Rendering = MakeShared<FJsonObject>();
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
	Rendering->SetNumberField(TEXT("unrecorded_warmup_passes"), 2);
	Rendering->SetNumberField(TEXT("streaming_timeout_seconds"), 5.0);
	Root->SetObjectField(TEXT("rendering"), Rendering);

	TArray<TSharedPtr<FJsonValue>> Objects;
	for (const FSWCaptureObject& Entry : CaptureObjects)
	{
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
	Root->SetObjectField(TEXT("randomization"), MakeShared<FJsonObject>());

	FString JsonText;
	const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&JsonText);
	if (!FJsonSerializer::Serialize(Root, Writer) || !FFileHelper::SaveStringToFile(JsonText, *Filename, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM))
	{
		OutError = FString::Printf(TEXT("Metadata save failed for %s"), *Filename);
		return false;
	}
	return true;
}

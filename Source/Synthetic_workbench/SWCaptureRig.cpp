#include "SWCaptureRig.h"

#include "Components/MeshComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/SceneComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "ContentStreaming.h"
#include "Engine/PointLight.h"
#include "Engine/Scene.h"
#include "Engine/Texture.h"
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

	// ---------------------------------------------------------------------------
	// Milestone 7: declared scene composition over twenty-one classes.
	//
	// The pattern is not duplicated here. It is read from the same
	// Config/SyntheticWorkbench/dataset_spec_m7.json that the external dataset audit
	// checks the generated split against, so the generator and its auditor cannot
	// disagree about what was supposed to be produced. Everything is file-local and
	// thread_local, mirroring the M6 domain-randomization pattern, because the
	// project's build path can rebuild SWCaptureRig.cpp but not regenerate headers.
	// ---------------------------------------------------------------------------

	constexpr int32 M7TrainBaseSeed = 710001;
	constexpr int32 M7ValidationBaseSeed = 720001;
	constexpr int32 M7TestBaseSeed = 730001;

	struct FM7CompositionPattern
	{
		int32 Period = 0;
		TArray<int32> TotalObjects;
		TArray<int32> PrimaryObjects;
		// Prefix sums have Period + 1 entries so a cursor is a closed-form lookup.
		TArray<int32> PrimaryPrefix;
		TArray<int32> SecondaryPrefix;
		int32 PrimaryPerPeriod = 0;
		int32 SecondaryPerPeriod = 0;
		TArray<int32> PrimaryClassIds;
		TArray<int32> SecondaryClassIds;
		int32 OrientationsPerClass = 3;
		FString SpecPath;
		bool bValid = false;
	};

	thread_local FM7CompositionPattern GSWM7Pattern;
	thread_local bool GSWM7CompositionActive = false;

	// ---------------------------------------------------------------------------
	// Milestone 7: per-class resting orientations.
	//
	// The first version applied the same three orientations to all twenty-one classes -
	// identity, pitch ninety and roll ninety, uniformly - which stands scissors on edge
	// and lays a mug on its side for a third of their appearances. Measured against the
	// real photographs, the bounding-box aspect ratio of our scissors spans a factor of
	// 14.8 between its tenth and ninetieth percentiles where the real ones span 1.4.
	//
	// A pose is now one of the object's own stable resting orientations, computed from
	// its mesh by Tools/Python/compute_stable_poses.py and declared in
	// Config/SyntheticWorkbench/resting_poses_m7.json. The file names the mesh-local axis
	// that ends up pointing at the ceiling, and the rotation is built here with
	// FQuat::FindBetweenNormals, so no Euler convention has to be agreed between the two.
	// That also removes the dependency on the hand-set pitch and roll the level carried:
	// the orientation is now derived rather than offset from an authored one.
	// ---------------------------------------------------------------------------

	struct FM7RestingPose
	{
		FVector UpAxisMesh = FVector::UpVector;
		float TopplingTiltDegrees = 0.0f;
		// Share of appearances this pose deserves, from the energy needed to tip out of it.
		// Drawing uniformly instead would stand a mug on its side in four appearances of
		// six, because it has four marginal side poses against two good upright ones.
		float Weight = 1.0f;
	};

	struct FM7RestingPoseTable
	{
		TMap<FString, TArray<FM7RestingPose>> ByClassName;
		FString ConfigPath;
		bool bValid = false;
	};

	thread_local FM7RestingPoseTable GSWM7RestingPoses;

	// ---------------------------------------------------------------------------
	// Milestone 7: photographic backdrop.
	//
	// M6 rendered the table against nothing. Twenty-eight percent of its false
	// positives on real images landed on background carrying no annotation, which is
	// what a detector does when it has never been shown what background looks like.
	// The backdrop is a plane carrying a photograph of an ordinary interior, placed
	// behind the table on the far side of the camera.
	//
	// Read from Config/SyntheticWorkbench/backdrops_m7.json for the same reason the
	// composition pattern is: the file is the single record of what was supposed to be
	// generated, and it can be audited without reading this translation unit.
	// ---------------------------------------------------------------------------

	struct FM7BackdropConfig
	{
		TArray<FString> TexturePaths;
		// Distance is derived from the frame's own field of view rather than sampled, so the
		// angle the plane subtends tracks the camera instead of drifting against it. The
		// bounds only stop the derivation running away if the configuration changes.
		float SafetyMargin = 0.92f;
		float DistanceMinCm = 150.0f;
		float DistanceMaxCm = 520.0f;
		float HalfWidthCm = 300.0f;
		float HalfHeightCm = 230.0f;
		float YawJitterDegrees = 20.0f;
		// Which way the plane must be turned relative to the camera azimuth for its
		// un-mirrored face to point at the camera. Kept in the config because the answer
		// depends on the winding of the plane mesh's UVs, so flipping it by 180 degrees
		// has to be a config change rather than a rebuild.
		float YawOffsetFromCameraDegrees = -90.0f;
		float BrightnessMin = 1.0f;
		float BrightnessMax = 1.0f;
		FString ConfigPath;
		bool bValid = false;
	};

	// What the current frame actually got, so the frame metadata can record it rather
	// than the reader having to re-derive it from the seed.
	struct FM7BackdropSample
	{
		bool bApplied = false;
		int32 TextureIndex = INDEX_NONE;
		FString TexturePath;
		float DistanceCm = 0.0f;
		float SubtendedDegrees = 0.0f;
		float YawOffsetDegrees = 0.0f;
		float Brightness = 1.0f;
	};

	// The table's surface, randomized per frame rather than matched to one real scene.
	//
	// It carried the calibration checkerboard, chosen to match the real tablecloth. That cloth
	// appears in two of the twelve YCB-V test scenes; the others are black office desks with
	// keyboards, plain wood, and a classroom of round tables and chairs. The published practice
	// for this dataset randomizes the surround - BlenderProc4BOP gives the room walls a random
	// CC0 material in every image - and a controlled comparison found varied backgrounds
	// beating domain-specific ones outright.
	struct FM7SurfaceConfig
	{
		bool bValid = false;
		FName ActorTag;
		FString ActorLabelFallback;
		TArray<FString> TableMaterials;
		float TintMin = 1.0f;
		float TintMax = 1.0f;
	};

	struct FM7SurfaceSample
	{
		int32 TableMaterialIndex = INDEX_NONE;
		FString TableMaterialPath;
		float Tint = 1.0f;
	};

	thread_local FM7SurfaceConfig GSWM7Surfaces;
	thread_local FM7SurfaceSample GSWM7SurfaceSample;
	// Unlabelled clutter, placed behind the objects so it cannot corrupt an annotation.
	//
	// The visible-mask pass renders only registered actors, so anything not registered is
	// invisible to it. An actor invisible to the mask must therefore never occlude a target in
	// the RGB frame, or the annotation would claim pixels the picture does not show. Keeping
	// every distractor further from the camera than the object cluster is what guarantees that,
	// and it needs no change to the mask pipeline at all.
	struct FM7DistractorConfig
	{
		bool bValid = false;
		FName ActorTag;
		int32 MinimumVisible = 2;
		int32 MaximumVisible = 6;
		float BehindMarginCm = 25.0f;
		float LateralSpreadCm = 90.0f;
		float DepthSpreadCm = 120.0f;
		float HeightMinCm = 0.0f;
		float HeightMaxCm = 45.0f;
		float ScaleMin = 0.4f;
		float ScaleMax = 2.2f;
		float TintMin = 0.05f;
		float TintMax = 0.9f;
		// Textured surfaces rather than a flat tint. The real clutter the detector fires on
		// is a printed cardboard box, a wall outlet and a sheet of paper on a table; what
		// separates them from our primitives is print and grain, not shape.
		TArray<FString> MaterialPaths;
		// Share of visible distractors that lie flat on the tabletop instead of floating
		// behind it. Still behind the object cluster, so D-069's rule is untouched.
		float TabletopShare = 0.0f;
		float TabletopFlattenZ = 0.12f;
		float TabletopMaxPitchRollDegrees = 4.0f;
	};

	thread_local FM7DistractorConfig GSWM7Distractors;
	thread_local int32 GSWM7DistractorsVisible = 0;

	thread_local FM7BackdropConfig GSWM7Backdrop;
	thread_local FM7BackdropSample GSWM7BackdropSample;

	// The sky light carries most of the illumination, and the real scenes are not one
	// lighting condition: tabletop means run 143.8 and 169.9 in two of the five calibration
	// scenes against 43.0 to 56.5 in the other three. Randomising this per frame covers the
	// range instead of pinning the median of a distribution with two modes.
	struct FM7AmbientConfig
	{
		float IntensityMin = 0.0f;
		float IntensityMax = 0.0f;
		bool bValid = false;
	};

	thread_local FM7AmbientConfig GSWM7Ambient;
	thread_local float GSWM7AmbientIntensity = -1.0f;

	bool IsM7BaseSeed(int32 BaseSeed)
	{
		return BaseSeed == M7TrainBaseSeed
			|| BaseSeed == M7ValidationBaseSeed
			|| BaseSeed == M7TestBaseSeed;
	}

	bool IsM7OutputDirectory(const FString& OutputDirectory)
	{
		FString Normalized = OutputDirectory;
		FPaths::NormalizeDirectoryName(Normalized);
		Normalized.ReplaceInline(TEXT("\\"), TEXT("/"));
		return Normalized.Contains(TEXT("/Saved/SyntheticWorkbench/M7/twenty_one_class_v1/"));
	}

	bool ReadIntArrayField(
		const TSharedPtr<FJsonObject>& Object,
		const TCHAR* Field,
		TArray<int32>& OutValues,
		FString& OutError)
	{
		const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
		if (!Object->TryGetArrayField(Field, Values) || Values == nullptr || Values->Num() == 0)
		{
			OutError = FString::Printf(TEXT("dataset spec field '%s' is missing or empty"), Field);
			return false;
		}
		OutValues.Reset();
		for (const TSharedPtr<FJsonValue>& Value : *Values)
		{
			OutValues.Add(static_cast<int32>(Value->AsNumber()));
		}
		return true;
	}

	bool LoadM7CompositionPattern(
		const FString& ProjectRoot,
		FM7CompositionPattern& OutPattern,
		FString& OutError)
	{
		OutPattern = FM7CompositionPattern();
		const FString SpecPath = FPaths::Combine(
			ProjectRoot, TEXT("Config"), TEXT("SyntheticWorkbench"), TEXT("dataset_spec_m7.json"));
		FString SpecText;
		if (!FFileHelper::LoadFileToString(SpecText, *SpecPath))
		{
			OutError = FString::Printf(TEXT("Could not read the M7 dataset specification: %s"), *SpecPath);
			return false;
		}
		TSharedPtr<FJsonObject> Root;
		const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(SpecText);
		if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
		{
			OutError = FString::Printf(TEXT("The M7 dataset specification is not valid JSON: %s"), *SpecPath);
			return false;
		}
		if (static_cast<int32>(Root->GetNumberField(TEXT("schema_version"))) != 2)
		{
			OutError = TEXT("The M7 dataset specification must declare schema_version 2");
			return false;
		}
		if (!ReadIntArrayField(Root, TEXT("primary_class_ids"), OutPattern.PrimaryClassIds, OutError)
			|| !ReadIntArrayField(Root, TEXT("secondary_class_ids"), OutPattern.SecondaryClassIds, OutError))
		{
			return false;
		}

		const TSharedPtr<FJsonObject>* Distribution = nullptr;
		if (!Root->TryGetObjectField(TEXT("scene_distribution"), Distribution) || Distribution == nullptr)
		{
			OutError = TEXT("The M7 dataset specification has no scene_distribution");
			return false;
		}
		OutPattern.Period = static_cast<int32>((*Distribution)->GetNumberField(TEXT("pattern_period")));
		const TArray<TSharedPtr<FJsonValue>>* Entries = nullptr;
		if (!(*Distribution)->TryGetArrayField(TEXT("pattern"), Entries) || Entries == nullptr)
		{
			OutError = TEXT("The M7 dataset specification has no composition pattern");
			return false;
		}
		if (Entries->Num() != OutPattern.Period || OutPattern.Period <= 0)
		{
			OutError = FString::Printf(
				TEXT("Composition pattern has %d entries but declares period %d"),
				Entries->Num(), OutPattern.Period);
			return false;
		}

		OutPattern.PrimaryPrefix.Add(0);
		OutPattern.SecondaryPrefix.Add(0);
		for (const TSharedPtr<FJsonValue>& Entry : *Entries)
		{
			const TSharedPtr<FJsonObject> Object = Entry->AsObject();
			if (!Object.IsValid())
			{
				OutError = TEXT("A composition pattern entry is not an object");
				return false;
			}
			const int32 Total = static_cast<int32>(Object->GetNumberField(TEXT("total_objects")));
			const int32 Primary = static_cast<int32>(Object->GetNumberField(TEXT("primary_objects")));
			if (Total < 0 || Primary < 0 || Primary > Total)
			{
				OutError = FString::Printf(
					TEXT("Invalid composition entry: total=%d primary=%d"), Total, Primary);
				return false;
			}
			OutPattern.TotalObjects.Add(Total);
			OutPattern.PrimaryObjects.Add(Primary);
			OutPattern.PrimaryPrefix.Add(OutPattern.PrimaryPrefix.Last() + Primary);
			OutPattern.SecondaryPrefix.Add(OutPattern.SecondaryPrefix.Last() + (Total - Primary));
		}
		OutPattern.PrimaryPerPeriod = OutPattern.PrimaryPrefix.Last();
		OutPattern.SecondaryPerPeriod = OutPattern.SecondaryPrefix.Last();

		const TSharedPtr<FJsonObject>* Pose = nullptr;
		if (Root->TryGetObjectField(TEXT("object_pose"), Pose) && Pose != nullptr)
		{
			OutPattern.OrientationsPerClass = static_cast<int32>(
				(*Pose)->GetNumberField(TEXT("minimum_orientations_per_class")));
		}
		if (OutPattern.OrientationsPerClass < 2)
		{
			OutError = TEXT("The M7 pose requirement must ask for more than one orientation");
			return false;
		}
		OutPattern.SpecPath = SpecPath;
		OutPattern.bValid = true;
		return true;
	}

	// Closed-form cursor: how many objects of one tier were issued before this frame.
	// Frame N is therefore reproducible without generating frames 0..N-1, which is the
	// random-access contract in D-015.
	int32 M7TierCursor(int32 FrameIndex, const TArray<int32>& Prefix, int32 PerPeriod, int32 Period)
	{
		return (FrameIndex / Period) * PerPeriod + Prefix[FrameIndex % Period];
	}

	// The class sequence across a whole split is one continuous cyclic walk, so every
	// class is issued an equal number of times rather than merely equally in
	// expectation. Mirrors Tools/Python/synthetic_workbench/composition_plan.py.
	void ComputeM7ClassAssignment(
		const FM7CompositionPattern& Pattern,
		int32 FrameIndex,
		TArray<int32>& OutClassIds,
		int32& OutTotalObjects,
		int32& OutPrimaryObjects)
	{
		OutClassIds.Reset();
		const int32 Slot = FrameIndex % Pattern.Period;
		OutTotalObjects = Pattern.TotalObjects[Slot];
		OutPrimaryObjects = Pattern.PrimaryObjects[Slot];
		const int32 SecondaryObjects = OutTotalObjects - OutPrimaryObjects;

		const int32 PrimaryCursor = M7TierCursor(
			FrameIndex, Pattern.PrimaryPrefix, Pattern.PrimaryPerPeriod, Pattern.Period);
		const int32 SecondaryCursor = M7TierCursor(
			FrameIndex, Pattern.SecondaryPrefix, Pattern.SecondaryPerPeriod, Pattern.Period);
		for (int32 Offset = 0; Offset < OutPrimaryObjects; ++Offset)
		{
			OutClassIds.Add(
				Pattern.PrimaryClassIds[(PrimaryCursor + Offset) % Pattern.PrimaryClassIds.Num()]);
		}
		for (int32 Offset = 0; Offset < SecondaryObjects; ++Offset)
		{
			OutClassIds.Add(
				Pattern.SecondaryClassIds[(SecondaryCursor + Offset) % Pattern.SecondaryClassIds.Num()]);
		}
	}

	bool LoadM7RestingPoses(
		const FString& ProjectRoot,
		FM7RestingPoseTable& OutTable,
		FString& OutError)
	{
		OutTable = FM7RestingPoseTable();
		const FString ConfigPath = FPaths::Combine(
			ProjectRoot, TEXT("Config/SyntheticWorkbench/resting_poses_m7.json"));
		FString Text;
		if (!FFileHelper::LoadFileToString(Text, *ConfigPath))
		{
			OutError = FString::Printf(TEXT("cannot read resting pose config '%s'"), *ConfigPath);
			return false;
		}
		TSharedPtr<FJsonObject> Root;
		const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Text);
		if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
		{
			OutError = FString::Printf(TEXT("resting pose config '%s' is not valid JSON"), *ConfigPath);
			return false;
		}
		const TSharedPtr<FJsonObject>* Objects = nullptr;
		if (!Root->TryGetObjectField(TEXT("objects"), Objects) || Objects == nullptr)
		{
			OutError = TEXT("resting pose config has no 'objects' member");
			return false;
		}
		for (const TPair<FString, TSharedPtr<FJsonValue>>& Pair : (*Objects)->Values)
		{
			const TSharedPtr<FJsonObject> Entry = Pair.Value->AsObject();
			if (!Entry.IsValid())
			{
				OutError = FString::Printf(TEXT("resting pose entry '%s' is not an object"), *Pair.Key);
				return false;
			}
			const TArray<TSharedPtr<FJsonValue>>* Poses = nullptr;
			if (!Entry->TryGetArrayField(TEXT("stable_poses"), Poses) || Poses == nullptr || Poses->Num() == 0)
			{
				OutError = FString::Printf(
					TEXT("class '%s' declares no stable pose; a class with none cannot be placed"),
					*Pair.Key);
				return false;
			}
			TArray<FM7RestingPose> Parsed;
			for (const TSharedPtr<FJsonValue>& Value : *Poses)
			{
				const TSharedPtr<FJsonObject> PoseObject = Value->AsObject();
				const TArray<TSharedPtr<FJsonValue>>* Axis = nullptr;
				if (!PoseObject.IsValid()
					|| !PoseObject->TryGetArrayField(TEXT("up_axis_mesh"), Axis)
					|| Axis == nullptr
					|| Axis->Num() != 3)
				{
					OutError = FString::Printf(TEXT("class '%s' has a malformed up_axis_mesh"), *Pair.Key);
					return false;
				}
				FM7RestingPose Pose;
				Pose.UpAxisMesh = FVector(
					(*Axis)[0]->AsNumber(), (*Axis)[1]->AsNumber(), (*Axis)[2]->AsNumber());
				if (Pose.UpAxisMesh.IsNearlyZero())
				{
					OutError = FString::Printf(TEXT("class '%s' has a zero-length up_axis_mesh"), *Pair.Key);
					return false;
				}
				Pose.UpAxisMesh.Normalize();
				PoseObject->TryGetNumberField(TEXT("toppling_tilt_degrees"), Pose.TopplingTiltDegrees);
				if (!PoseObject->TryGetNumberField(TEXT("weight"), Pose.Weight) || Pose.Weight < 0.0f)
				{
					OutError = FString::Printf(
						TEXT("class '%s' has a pose with a missing or negative weight"), *Pair.Key);
					return false;
				}
				Parsed.Add(Pose);
			}
			OutTable.ByClassName.Add(Pair.Key, MoveTemp(Parsed));
		}
		if (OutTable.ByClassName.Num() == 0)
		{
			OutError = TEXT("resting pose config declares no classes");
			return false;
		}
		OutTable.ConfigPath = ConfigPath;
		OutTable.bValid = true;
		return true;
	}

	bool LoadM7BackdropConfig(
		const FString& ProjectRoot,
		FM7BackdropConfig& OutConfig,
		FString& OutError)
	{
		const FString ConfigPath =
			FPaths::Combine(ProjectRoot, TEXT("Config/SyntheticWorkbench/backdrops_m7.json"));
		FString Text;
		if (!FFileHelper::LoadFileToString(Text, *ConfigPath))
		{
			OutError = FString::Printf(TEXT("cannot read backdrop config '%s'"), *ConfigPath);
			return false;
		}

		TSharedPtr<FJsonObject> Root;
		const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Text);
		if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
		{
			OutError = FString::Printf(TEXT("backdrop config '%s' is not valid JSON"), *ConfigPath);
			return false;
		}

		const TArray<TSharedPtr<FJsonValue>>* Textures = nullptr;
		if (!Root->TryGetArrayField(TEXT("textures"), Textures)
			|| Textures == nullptr
			|| Textures->Num() == 0)
		{
			OutError = TEXT("backdrop config lists no textures");
			return false;
		}
		OutConfig.TexturePaths.Reset();
		for (const TSharedPtr<FJsonValue>& Value : *Textures)
		{
			OutConfig.TexturePaths.Add(Value->AsString());
		}

		// TryGetNumberField writes a double, so each value is read into one and narrowed
		// only if the field was actually present, leaving the declared default otherwise.
		auto ReadFloat = [](const TSharedPtr<FJsonObject>& Object, const TCHAR* Field, float& Out)
		{
			double Value = 0.0;
			if (Object->TryGetNumberField(Field, Value))
			{
				Out = static_cast<float>(Value);
			}
		};

		const TSharedPtr<FJsonObject>* Placement = nullptr;
		if (Root->TryGetObjectField(TEXT("placement"), Placement) && Placement != nullptr)
		{
			ReadFloat(*Placement, TEXT("yaw_jitter_degrees"), OutConfig.YawJitterDegrees);
			ReadFloat(*Placement, TEXT("yaw_offset_from_camera_degrees"),
				OutConfig.YawOffsetFromCameraDegrees);
			const TSharedPtr<FJsonObject>* Fit = nullptr;
			if ((*Placement)->TryGetObjectField(TEXT("fit_to_field_of_view"), Fit)
				&& Fit != nullptr)
			{
				ReadFloat(*Fit, TEXT("safety_margin"), OutConfig.SafetyMargin);
				ReadFloat(*Fit, TEXT("distance_min_cm"), OutConfig.DistanceMinCm);
				ReadFloat(*Fit, TEXT("distance_max_cm"), OutConfig.DistanceMaxCm);
			}
		}
		const TSharedPtr<FJsonObject>* Plane = nullptr;
		if (Root->TryGetObjectField(TEXT("plane"), Plane) && Plane != nullptr)
		{
			float Width = OutConfig.HalfWidthCm * 2.0f;
			float Height = OutConfig.HalfHeightCm * 2.0f;
			ReadFloat(*Plane, TEXT("width_cm"), Width);
			ReadFloat(*Plane, TEXT("height_cm"), Height);
			OutConfig.HalfWidthCm = Width * 0.5f;
			OutConfig.HalfHeightCm = Height * 0.5f;
		}
		const TSharedPtr<FJsonObject>* Brightness = nullptr;
		if (Root->TryGetObjectField(TEXT("brightness"), Brightness) && Brightness != nullptr)
		{
			ReadFloat(*Brightness, TEXT("minimum"), OutConfig.BrightnessMin);
			ReadFloat(*Brightness, TEXT("maximum"), OutConfig.BrightnessMax);
		}

		if (OutConfig.DistanceMinCm <= 0.0f || OutConfig.DistanceMaxCm < OutConfig.DistanceMinCm)
		{
			OutError = TEXT("backdrop distance range is empty or non-positive");
			return false;
		}

		OutConfig.ConfigPath = ConfigPath;
		OutConfig.bValid = true;
		return true;
	}

	bool LoadM7SurfaceConfig(
		const FString& ProjectRoot,
		FM7SurfaceConfig& OutConfig,
		FString& OutError)
	{
		const FString ConfigPath =
			FPaths::Combine(ProjectRoot, TEXT("Config/SyntheticWorkbench/surfaces_m7.json"));
		FString Text;
		if (!FFileHelper::LoadFileToString(Text, *ConfigPath))
		{
			OutError = FString::Printf(TEXT("cannot read surface config '%s'"), *ConfigPath);
			return false;
		}
		TSharedPtr<FJsonObject> Root;
		const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Text);
		if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
		{
			OutError = FString::Printf(TEXT("surface config '%s' is not valid JSON"), *ConfigPath);
			return false;
		}
		const TSharedPtr<FJsonObject>* Table = nullptr;
		if (!Root->TryGetObjectField(TEXT("table"), Table) || Table == nullptr)
		{
			OutError = TEXT("surface config has no 'table' object");
			return false;
		}
		FString Tag;
		(*Table)->TryGetStringField(TEXT("actor_tag"), Tag);
		OutConfig.ActorTag = FName(*Tag);
		(*Table)->TryGetStringField(TEXT("actor_label_fallback"), OutConfig.ActorLabelFallback);

		const TArray<TSharedPtr<FJsonValue>>* Materials = nullptr;
		if (!(*Table)->TryGetArrayField(TEXT("materials"), Materials)
			|| Materials == nullptr
			|| Materials->Num() == 0)
		{
			OutError = TEXT("surface config lists no table materials");
			return false;
		}
		OutConfig.TableMaterials.Reset();
		for (const TSharedPtr<FJsonValue>& Value : *Materials)
		{
			FString Path;
			if (Value.IsValid() && Value->TryGetString(Path) && !Path.IsEmpty())
			{
				OutConfig.TableMaterials.Add(Path);
			}
		}
		if (OutConfig.TableMaterials.Num() == 0)
		{
			OutError = TEXT("surface config table materials are all empty");
			return false;
		}
		double TintValue = 0.0;
		if ((*Table)->TryGetNumberField(TEXT("tint_min"), TintValue))
		{
			OutConfig.TintMin = static_cast<float>(TintValue);
		}
		if ((*Table)->TryGetNumberField(TEXT("tint_max"), TintValue))
		{
			OutConfig.TintMax = static_cast<float>(TintValue);
		}
		OutConfig.bValid = true;
		return true;
	}

	bool LoadM7DistractorConfig(
		const FString& ProjectRoot,
		FM7DistractorConfig& OutConfig,
		FString& OutError)
	{
		const FString ConfigPath =
			FPaths::Combine(ProjectRoot, TEXT("Config/SyntheticWorkbench/distractors_m7.json"));
		FString Text;
		if (!FFileHelper::LoadFileToString(Text, *ConfigPath))
		{
			OutError = FString::Printf(TEXT("cannot read distractor config '%s'"), *ConfigPath);
			return false;
		}
		TSharedPtr<FJsonObject> Root;
		const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Text);
		if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
		{
			OutError = FString::Printf(TEXT("distractor config '%s' is not valid JSON"), *ConfigPath);
			return false;
		}
		const TSharedPtr<FJsonObject>* Placement = nullptr;
		if (!Root->TryGetObjectField(TEXT("placement"), Placement) || Placement == nullptr)
		{
			OutError = TEXT("distractor config has no 'placement' object");
			return false;
		}
		FString Tag;
		(*Placement)->TryGetStringField(TEXT("actor_tag"), Tag);
		OutConfig.ActorTag = FName(*Tag);
		auto ReadNumber = [](const TSharedPtr<FJsonObject>& Object, const TCHAR* Field, auto& Out)
		{
			double Value = 0.0;
			if (Object->TryGetNumberField(Field, Value))
			{
				Out = static_cast<std::remove_reference_t<decltype(Out)>>(Value);
			}
		};
		ReadNumber(*Placement, TEXT("minimum_visible"), OutConfig.MinimumVisible);
		ReadNumber(*Placement, TEXT("maximum_visible"), OutConfig.MaximumVisible);
		ReadNumber(*Placement, TEXT("behind_margin_cm"), OutConfig.BehindMarginCm);
		ReadNumber(*Placement, TEXT("lateral_spread_cm"), OutConfig.LateralSpreadCm);
		ReadNumber(*Placement, TEXT("depth_spread_cm"), OutConfig.DepthSpreadCm);
		ReadNumber(*Placement, TEXT("height_min_cm"), OutConfig.HeightMinCm);
		ReadNumber(*Placement, TEXT("height_max_cm"), OutConfig.HeightMaxCm);
		ReadNumber(*Placement, TEXT("scale_min"), OutConfig.ScaleMin);
		ReadNumber(*Placement, TEXT("scale_max"), OutConfig.ScaleMax);

		const TSharedPtr<FJsonObject>* Appearance = nullptr;
		if (Root->TryGetObjectField(TEXT("appearance"), Appearance) && Appearance != nullptr)
		{
			const TArray<TSharedPtr<FJsonValue>>* Materials = nullptr;
			if ((*Appearance)->TryGetArrayField(TEXT("materials"), Materials) && Materials != nullptr)
			{
				for (const TSharedPtr<FJsonValue>& Value : *Materials)
				{
					const FString Path = Value->AsString();
					if (!Path.IsEmpty())
					{
						OutConfig.MaterialPaths.Add(Path);
					}
				}
			}
		}

		const TSharedPtr<FJsonObject>* Tabletop = nullptr;
		if (Root->TryGetObjectField(TEXT("tabletop"), Tabletop) && Tabletop != nullptr)
		{
			ReadNumber(*Tabletop, TEXT("share"), OutConfig.TabletopShare);
			ReadNumber(*Tabletop, TEXT("flatten_z"), OutConfig.TabletopFlattenZ);
			ReadNumber(*Tabletop, TEXT("max_pitch_roll_degrees"), OutConfig.TabletopMaxPitchRollDegrees);
			if (OutConfig.TabletopShare < 0.0f || OutConfig.TabletopShare > 1.0f)
			{
				OutError = TEXT("distractor tabletop share must lie between zero and one");
				return false;
			}
		}
		OutConfig.bValid = true;
		return true;
	}

	bool LoadM7AmbientConfig(
		const FString& ProjectRoot,
		FM7AmbientConfig& OutConfig,
		FString& OutError)
	{
		const FString ConfigPath =
			FPaths::Combine(ProjectRoot, TEXT("Config/SyntheticWorkbench/lighting_m7.json"));
		FString Text;
		if (!FFileHelper::LoadFileToString(Text, *ConfigPath))
		{
			OutError = FString::Printf(TEXT("cannot read lighting config '%s'"), *ConfigPath);
			return false;
		}
		TSharedPtr<FJsonObject> Root;
		const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Text);
		if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
		{
			OutError = FString::Printf(TEXT("lighting config '%s' is not valid JSON"), *ConfigPath);
			return false;
		}
		const TSharedPtr<FJsonObject>* Ambient = nullptr;
		if (!Root->TryGetObjectField(TEXT("ambient"), Ambient) || Ambient == nullptr)
		{
			OutError = TEXT("lighting config has no 'ambient' section");
			return false;
		}
		double Minimum = 0.0;
		double Maximum = 0.0;
		if (!(*Ambient)->TryGetNumberField(TEXT("intensity_min"), Minimum)
			|| !(*Ambient)->TryGetNumberField(TEXT("intensity_max"), Maximum)
			|| Maximum < Minimum
			|| Minimum < 0.0)
		{
			OutError = TEXT("ambient intensity range is missing or empty");
			return false;
		}
		OutConfig.IntensityMin = static_cast<float>(Minimum);
		OutConfig.IntensityMax = static_cast<float>(Maximum);
		OutConfig.bValid = true;
		return true;
	}

	// Frame index offset parsed from the output directory.
	//
	// The declared training split is 3000 frames and the editor cannot render that many in
	// one batch on this machine: two attempts died with a fatal allocation failure after
	// about 700 and 870 frames, on 16 GB of physical memory with Lumen and persistent
	// rendering state. Splitting the run is the only way through, and a frame's seed comes
	// from the base seed and its index, so a second batch starting at index zero would
	// reproduce the first batch's frames exactly.
	//
	// The offset therefore travels in the directory name, as "..._from000700", because the
	// project's build path can rebuild this file but cannot add a property to the header.
	// A directory without the suffix means offset zero, which is every existing run.
	int32 ParseFrameIndexOffset(const FString& OutputDirectory)
	{
		FString Normalized = OutputDirectory;
		FPaths::NormalizeDirectoryName(Normalized);
		Normalized.ReplaceInline(TEXT("\\"), TEXT("/"));
		const FString Leaf = FPaths::GetCleanFilename(Normalized);
		int32 MarkerIndex = INDEX_NONE;
		if (!Leaf.FindLastChar(TEXT('_'), MarkerIndex))
		{
			return 0;
		}
		const FString Tail = Leaf.RightChop(MarkerIndex + 1);
		if (!Tail.StartsWith(TEXT("from")))
		{
			return 0;
		}
		const FString Digits = Tail.RightChop(4);
		if (Digits.IsEmpty() || !Digits.IsNumeric())
		{
			return 0;
		}
		return FMath::Max(0, FCString::Atoi(*Digits));
	}

	// Found by tag rather than by name so the level can rename or duplicate the actor
	// without the generator losing track of it.
	AActor* FindActorByTag(UWorld* World, const FName& Tag)
	{
		if (World == nullptr)
		{
			return nullptr;
		}
		for (TActorIterator<AActor> It(World); It; ++It)
		{
			if (IsValid(*It) && It->ActorHasTag(Tag))
			{
				return *It;
			}
		}
		return nullptr;
	}

	// Seeded from the frame like everything else, and from its own salt so that adding it
	// does not shift the placement stream that was measured before it existed.
	void ApplyM7Ambient(UWorld* World, int32 AmbientSeed)
	{
		GSWM7AmbientIntensity = -1.0f;
		if (!GSWM7Ambient.bValid)
		{
			return;
		}
		static const FName AmbientTag(TEXT("SWM7Ambient"));
		AActor* Actor = FindActorByTag(World, AmbientTag);
		if (Actor == nullptr)
		{
			return;
		}
		USkyLightComponent* Component = Actor->FindComponentByClass<USkyLightComponent>();
		if (Component == nullptr)
		{
			return;
		}
		FRandomStream Stream(AmbientSeed);
		const float Intensity =
			Stream.FRandRange(GSWM7Ambient.IntensityMin, GSWM7Ambient.IntensityMax);
		Component->SetIntensity(Intensity);
		// No RecaptureSky here. It was added to make the intensity reach the frame and did
		// not: two batches recording 2.7 to 13.9 and 1.9 to 25.7 rendered within 0.005 of a
		// grey level of each other either way, because the capture runs in the same
		// game-thread call that sets it. Rebuilding the irradiance every frame only cost
		// memory, and a long run exhausted it. Per-frame level variation comes from the
		// point light, which does respond inside a frame.
		GSWM7AmbientIntensity = Intensity;
	}

	AActor* FindM7BackdropActor(UWorld* World)
	{
		if (World == nullptr)
		{
			return nullptr;
		}
		static const FName BackdropTag(TEXT("SWM7Backdrop"));
		for (TActorIterator<AActor> It(World); It; ++It)
		{
			if (IsValid(*It) && It->ActorHasTag(BackdropTag))
			{
				return *It;
			}
		}
		return nullptr;
	}

	// Position the backdrop for one frame and record what it was given.
	//
	// The plane is centred on the view axis, so it stays framed whatever azimuth the
	// camera drew, but its own yaw carries a jitter: a backdrop held exactly square to
	// the camera would show identical fronto-parallel geometry in every single frame,
	// which is a stronger regularity than the room corner this replaces.
	//
	// The seed arrives already derived because the mixing function is a private member of
	// the rig and this translation unit cannot add members to it. It must be a stream of
	// its own rather than draws from the sampler's stream: consuming values there would
	// shift every object placement that follows and silently invalidate the pilots
	// already measured.
	void ApplyM7Surfaces(UWorld* World, int32 SurfaceSeed, FM7SurfaceSample& OutSample)
	{
		OutSample = FM7SurfaceSample();
		if (!GSWM7Surfaces.bValid || World == nullptr)
		{
			return;
		}
		AActor* Table = FindActorByTag(World, GSWM7Surfaces.ActorTag);
		if (Table == nullptr && !GSWM7Surfaces.ActorLabelFallback.IsEmpty())
		{
			// The table predates this and carries no tag. Fall back to its name rather than
			// requiring an edit to the level, which would not survive being reopened elsewhere.
			for (TActorIterator<AActor> It(World); It; ++It)
			{
				if (IsValid(*It) && It->GetName() == GSWM7Surfaces.ActorLabelFallback)
				{
					Table = *It;
					break;
				}
			}
		}
		if (Table == nullptr)
		{
			return;
		}
		FRandomStream Stream(SurfaceSeed);
		OutSample.TableMaterialIndex = Stream.RandRange(0, GSWM7Surfaces.TableMaterials.Num() - 1);
		OutSample.TableMaterialPath = GSWM7Surfaces.TableMaterials[OutSample.TableMaterialIndex];

		UStaticMeshComponent* Component = Table->FindComponentByClass<UStaticMeshComponent>();
		if (Component == nullptr)
		{
			return;
		}
		UMaterialInterface* Material =
			LoadObject<UMaterialInterface>(nullptr, *OutSample.TableMaterialPath);
		if (Material == nullptr)
		{
			return;
		}
		// A dynamic instance over the chosen material, so the tint varies per frame without
		// editing seven assets. Recreated each frame because the material underneath changes.
		UMaterialInstanceDynamic* Dynamic =
			UMaterialInstanceDynamic::Create(Material, Component);
		if (Dynamic == nullptr)
		{
			Component->SetMaterial(0, Material);
			return;
		}
		OutSample.Tint = Stream.FRandRange(GSWM7Surfaces.TintMin, GSWM7Surfaces.TintMax);
		Dynamic->SetVectorParameterValue(
			TEXT("Tint"), FLinearColor(OutSample.Tint, OutSample.Tint, OutSample.Tint, 1.0f));
		Component->SetMaterial(0, Dynamic);
	}

	void ApplyM7Distractors(
		UWorld* World,
		const FSWFrameRandomizationSample& Sample,
		int32 DistractorSeed)
	{
		GSWM7DistractorsVisible = 0;
		if (!GSWM7Distractors.bValid || World == nullptr)
		{
			return;
		}
		TArray<AActor*> Actors;
		for (TActorIterator<AActor> It(World); It; ++It)
		{
			if (IsValid(*It) && It->ActorHasTag(GSWM7Distractors.ActorTag))
			{
				Actors.Add(*It);
			}
		}
		if (Actors.Num() == 0)
		{
			return;
		}
		// Deterministic order, so the same seed lays out the same scene whatever order the
		// actor iterator happens to return them in.
		Actors.Sort([](const AActor& Left, const AActor& Right)
		{
			return Left.GetName() < Right.GetName();
		});

		FRandomStream Stream(DistractorSeed);
		const int32 Wanted = Stream.RandRange(
			FMath::Min(GSWM7Distractors.MinimumVisible, Actors.Num()),
			FMath::Min(GSWM7Distractors.MaximumVisible, Actors.Num()));

		// Away from the camera, in the plane. The objects sit around Sample.ObjectLocation and
		// the camera looks in from its azimuth, so this direction is where "behind" is.
		const float AwayRadians = FMath::DegreesToRadians(Sample.CameraAzimuthDegrees + 180.0f);
		const FVector Away(FMath::Cos(AwayRadians), FMath::Sin(AwayRadians), 0.0f);
		const FVector Across(-Away.Y, Away.X, 0.0f);

		for (int32 Index = 0; Index < Actors.Num(); ++Index)
		{
			AActor* Actor = Actors[Index];
			if (Index >= Wanted)
			{
				Actor->SetActorHiddenInGame(true);
				continue;
			}
			Actor->SetActorHiddenInGame(false);
			++GSWM7DistractorsVisible;

			// A share of them lies flat on the tabletop rather than floating behind it. A
			// sheet of paper on a wooden table is the single largest source of confident
			// background false positives and the scene had no analogue of it. They stay
			// behind the object cluster by the same margin, so an actor the mask pass
			// cannot see still cannot occlude a target - D-069's rule is untouched.
			const bool bOnTabletop = Stream.FRand() < GSWM7Distractors.TabletopShare;
			const float Depth = GSWM7Distractors.BehindMarginCm
				+ Stream.FRandRange(0.0f, bOnTabletop
					? FMath::Min(40.0f, GSWM7Distractors.DepthSpreadCm)
					: GSWM7Distractors.DepthSpreadCm);
			const float Lateral = Stream.FRandRange(
				-GSWM7Distractors.LateralSpreadCm, GSWM7Distractors.LateralSpreadCm);
			const float Height = bOnTabletop
				? 0.0f
				: Stream.FRandRange(GSWM7Distractors.HeightMinCm, GSWM7Distractors.HeightMaxCm);
			const FVector Location = Sample.ObjectLocation + Away * Depth + Across * Lateral
				+ FVector(0.0f, 0.0f, Height);
			const float TiltLimit = bOnTabletop
				? GSWM7Distractors.TabletopMaxPitchRollDegrees
				: 20.0f;
			const FRotator Rotation(
				Stream.FRandRange(-TiltLimit, TiltLimit),
				Stream.FRandRange(0.0f, 360.0f),
				Stream.FRandRange(-TiltLimit, TiltLimit));
			const float Scale =
				Stream.FRandRange(GSWM7Distractors.ScaleMin, GSWM7Distractors.ScaleMax);
			Actor->SetActorLocationAndRotation(
				Location, Rotation, false, nullptr, ETeleportType::TeleportPhysics);
			// Per-axis variation kept mild. It multiplies the scale rather than replacing it,
			// so a wide range here compounds with the range above - that is how the first
			// attempt reached three and a half metres from a stated maximum of 2.2.
			// Flattening the vertical axis turns a cube into a slab and a cylinder into a
			// disc, which is the shape of the paper, the box lid and the folder the real
			// frames contain.
			const float VerticalFactor = bOnTabletop ? GSWM7Distractors.TabletopFlattenZ : 1.0f;
			Actor->SetActorScale3D(FVector(
				Scale * Stream.FRandRange(0.7f, 1.3f),
				Scale * Stream.FRandRange(0.7f, 1.3f),
				Scale * Stream.FRandRange(0.7f, 1.3f) * VerticalFactor));

			UStaticMeshComponent* Component = Actor->FindComponentByClass<UStaticMeshComponent>();
			if (Component == nullptr)
			{
				continue;
			}
			// A textured surface drawn per frame, then tinted. The tint alone left every
			// distractor a flat colour, and print and grain are what the real clutter has.
			UMaterialInterface* Surface = nullptr;
			if (GSWM7Distractors.MaterialPaths.Num() > 0)
			{
				const int32 MaterialIndex =
					Stream.RandRange(0, GSWM7Distractors.MaterialPaths.Num() - 1);
				Surface = LoadObject<UMaterialInterface>(
					nullptr, *GSWM7Distractors.MaterialPaths[MaterialIndex]);
			}
			UMaterialInstanceDynamic* Dynamic =
				Cast<UMaterialInstanceDynamic>(Component->GetMaterial(0));
			// Only build a new dynamic instance when the drawn surface is not the one
			// already on the component. Replacing it every frame would allocate one per
			// distractor per frame, and this project already has a run that dies on a
			// single large allocation after a few hundred frames.
			if (Surface != nullptr && (Dynamic == nullptr || Dynamic->Parent != Surface))
			{
				Dynamic = UMaterialInstanceDynamic::Create(Surface, Component);
				Component->SetMaterial(0, Dynamic);
			}
			else if (Dynamic == nullptr)
			{
				Dynamic = Component->CreateAndSetMaterialInstanceDynamic(0);
			}
			if (Dynamic != nullptr)
			{
				const FLinearColor Tint(
					Stream.FRandRange(GSWM7Distractors.TintMin, GSWM7Distractors.TintMax),
					Stream.FRandRange(GSWM7Distractors.TintMin, GSWM7Distractors.TintMax),
					Stream.FRandRange(GSWM7Distractors.TintMin, GSWM7Distractors.TintMax),
					1.0f);
				Dynamic->SetVectorParameterValue(TEXT("Tint"), Tint);
			}
		}
	}

	void ApplyM7Backdrop(
		AActor* BackdropActor,
		const FSWFrameRandomizationSample& Sample,
		int32 BackdropSeed,
		FM7BackdropSample& OutSample)
	{
		OutSample = FM7BackdropSample();
		if (!GSWM7Backdrop.bValid || !IsValid(BackdropActor))
		{
			return;
		}

		FRandomStream Stream(BackdropSeed);

		const int32 TextureCount = GSWM7Backdrop.TexturePaths.Num();
		OutSample.TextureIndex = Stream.RandRange(0, TextureCount - 1);
		OutSample.TexturePath = GSWM7Backdrop.TexturePaths[OutSample.TextureIndex];
		OutSample.YawOffsetDegrees =
			Stream.FRandRange(-GSWM7Backdrop.YawJitterDegrees, GSWM7Backdrop.YawJitterDegrees);

		// Place the plane as close as its own size allows for the field of view this frame
		// drew, rather than at an independently sampled distance.
		//
		// Held at a fixed distance the plane subtended 78 degrees while the camera saw 55 to
		// 68, magnifying background content by a constant 1.20 relative to looking through a
		// window at the same scene. Derived, the subtended angle follows the camera and the
		// magnification lands between 0.96 and 1.18 instead of sitting high in every frame.
		//
		// The limit comes from the far edge, which the yaw jitter pushes to a depth of
		// D + W sin(phi): covering the frustum needs W(cos phi - tan(fov/2) sin phi) at least
		// tan(fov/2) D, and the same relation vertically with the half height. Whichever
		// binds first sets the distance.
		{
			const float HalfFov = FMath::DegreesToRadians(Sample.CameraFovDegrees * 0.5f);
			const float TanHorizontal = FMath::Tan(HalfFov);
			const float Aspect = 4.0f / 3.0f;
			const float TanVertical = TanHorizontal / Aspect;
			const float JitterRadians =
				FMath::DegreesToRadians(GSWM7Backdrop.YawJitterDegrees);
			const float CosJitter = FMath::Cos(JitterRadians);
			const float SinJitter = FMath::Sin(JitterRadians);

			const float HorizontalLimit = TanHorizontal > KINDA_SMALL_NUMBER
				? GSWM7Backdrop.HalfWidthCm * (CosJitter - TanHorizontal * SinJitter) / TanHorizontal
				: GSWM7Backdrop.DistanceMaxCm;
			const float VerticalLimit = TanVertical > KINDA_SMALL_NUMBER
				? GSWM7Backdrop.HalfHeightCm * (CosJitter - TanVertical * SinJitter) / TanVertical
				: GSWM7Backdrop.DistanceMaxCm;

			const float FromCamera = FMath::Clamp(
				FMath::Min(HorizontalLimit, VerticalLimit) * GSWM7Backdrop.SafetyMargin,
				GSWM7Backdrop.DistanceMinCm + Sample.CameraDistanceCm,
				GSWM7Backdrop.DistanceMaxCm + Sample.CameraDistanceCm);

			OutSample.DistanceCm = FromCamera - Sample.CameraDistanceCm;
			OutSample.SubtendedDegrees = FMath::RadiansToDegrees(
				2.0f * FMath::Atan(GSWM7Backdrop.HalfWidthCm / FMath::Max(FromCamera, 1.0f)));
		}
		OutSample.Brightness =
			Stream.FRandRange(GSWM7Backdrop.BrightnessMin, GSWM7Backdrop.BrightnessMax);

		const float AwayFromCameraDegrees = Sample.CameraAzimuthDegrees + 180.0f;
		const float AwayRadians = FMath::DegreesToRadians(AwayFromCameraDegrees);
		const FVector Location(
			Sample.ObjectLocation.X + FMath::Cos(AwayRadians) * OutSample.DistanceCm,
			Sample.ObjectLocation.Y + FMath::Sin(AwayRadians) * OutSample.DistanceCm,
			// Height is left alone: the plane was seated with its lower edge on the floor
			// when it was placed, and nothing per-frame should lift it off.
			BackdropActor->GetActorLocation().Z);

		// Only yaw is driven. Pitch, roll and scale were set by hand in the editor after a
		// constructed rotation produced a mirrored, upside-down image: which face of the
		// plane mesh carries un-mirrored UVs is a property of the asset, established by
		// looking at a render. Rebuilding the whole rotation here would silently revert
		// that, and since this runs every frame the editor fix would not survive a batch.
		FRotator Rotation = BackdropActor->GetActorRotation();
		Rotation.Yaw = Sample.CameraAzimuthDegrees
			+ GSWM7Backdrop.YawOffsetFromCameraDegrees
			+ OutSample.YawOffsetDegrees;
		BackdropActor->SetActorLocationAndRotation(
			Location, Rotation, false, nullptr, ETeleportType::TeleportPhysics);

		UStaticMeshComponent* Component =
			BackdropActor->FindComponentByClass<UStaticMeshComponent>();
		if (Component == nullptr)
		{
			return;
		}

		UMaterialInstanceDynamic* Dynamic = Cast<UMaterialInstanceDynamic>(Component->GetMaterial(0));
		if (Dynamic == nullptr)
		{
			Dynamic = Component->CreateAndSetMaterialInstanceDynamic(0);
		}
		if (Dynamic == nullptr)
		{
			return;
		}

		UTexture* Texture = LoadObject<UTexture>(nullptr, *OutSample.TexturePath);
		if (Texture != nullptr)
		{
			Dynamic->SetTextureParameterValue(TEXT("BackdropTexture"), Texture);
		}
		Dynamic->SetScalarParameterValue(TEXT("Brightness"), OutSample.Brightness);
		OutSample.bApplied = Texture != nullptr;
	}

	// Screen-space extent of an actor's world bounds, in normalized [-1,1] device
	// coordinates. Used to repair placements that would bury an object before anything
	// is rendered: an axis-aligned box always covers at least as much as the true
	// silhouette, so keeping box coverage under the repair threshold keeps measured
	// occlusion comfortably under the declared 70% ceiling.
	// The three fixed orientations that used to live here — identity, pitch ninety and
	// roll ninety, applied to every class alike — are gone. They were an improvement on
	// M6, which froze pitch and roll entirely and cost the power drill its accuracy, but
	// they are not what a resting object does: see the per-class table above.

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
	// Lumen accumulates across frames, and a capture that discards its rendering state has
	// no history for it to accumulate into: with this false, switching the capture from no
	// global illumination to Lumen produced byte-identical renders.
	// Disabled again. Enabling it was what let Lumen work at all, and it is also the only
	// plausible source of the failure that stops every long run at exactly frame 700 with a
	// single 3.4 GiB allocation: with the rendering state persisted, Lumen keeps a surface
	// cache that grows as the camera sees new geometry, and capping every texture at 1024
	// changed neither the frame count nor the allocation size. Generating the dataset at
	// all outweighs Lumen's measured contribution, which was 0.17 of a grey level.
	RgbCapture->bAlwaysPersistRenderingState = false;
	// Without this, none of the post process settings below apply at all. The component was
	// carrying a blend weight of zero, which blends its own settings in at zero strength,
	// and the effect was silent: manual exposure, the bloom and depth of field and motion
	// blur overrides and the whole film curve had never once taken effect, and every
	// tonemapper value tried against them measured as a 0.3 grey level no-op, including a
	// deliberately extreme film slope. MaskCapture, built by the same constructor, carried
	// 1.0, so the zero was set by hand in the level and serialised there.
	RgbCapture->PostProcessBlendWeight = 1.0f;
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
	// MegaLights stays off: it samples lights stochastically, which is noise the dataset
	// does not need.
	//
	// Lumen global illumination and reflections are on. They were disabled for M6 to keep
	// a repeatable baseline, and the cost of that turned out to be large: with reflections
	// off, synthetic objects carried no specular highlight tail at all, measuring a
	// p90/p50 luminance of 1.24 to 1.31 against 2.54 on the real calibration images, and
	// that single gap dominated every other lighting error. It also made sky lights and
	// ambient cubemaps inert, since both reach the frame through these paths, which cost
	// several rounds of tuning against settings that could not take effect.
	//
	// Reproducibility against M6 is not a reason to keep them off, because M6 was
	// rejected. Reproducibility within M7 still holds: placement, camera and backdrop all
	// derive from the frame seed, and the temporal state Lumen keeps is warmed by the same
	// mask proxy warmup the capture already performs.
	RgbCapture->PostProcessSettings.bOverride_bMegaLights = true;
	RgbCapture->PostProcessSettings.bMegaLights = false;
	RgbCapture->PostProcessSettings.bOverride_DynamicGlobalIlluminationMethod = true;
	RgbCapture->PostProcessSettings.DynamicGlobalIlluminationMethod = EDynamicGlobalIlluminationMethod::Lumen;
	RgbCapture->PostProcessSettings.bOverride_ReflectionMethod = true;
	RgbCapture->PostProcessSettings.ReflectionMethod = EReflectionMethod::Lumen;
	RgbCapture->PostProcessSettings.bOverride_AmbientOcclusionIntensity = true;
	RgbCapture->PostProcessSettings.AmbientOcclusionIntensity = 0.0f;
	// Half the filmic tone curve, chosen by measurement against the real calibration split
	// rather than for a look. At full strength the curve rolls highlights off so completely
	// that the frame never clips, against 6.25 percent of pixels clipped in the real images,
	// and frame p90/p50 sits 21 percent low. Bypassed entirely, the frame statistics match
	// but the objects gain contrast they should not have: their p90/p50 goes 22 percent high
	// and p10/p50 52 percent. Summed across ten measured statistics the two extremes score
	// 178 and 175; half scores 156, and it is the only setting where the objects and the
	// frame are both close.
	RgbCapture->PostProcessSettings.bOverride_ToneCurveAmount = true;
	RgbCapture->PostProcessSettings.ToneCurveAmount = 0.5f;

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

	auto ConfigureTarget = [this](TObjectPtr<UTextureRenderTarget2D>& Target, const TCHAR* Name, const FLinearColor& ClearColor, int32 Width, int32 Height, float TargetGamma)
	{
		if (!Target)
		{
			Target = NewObject<UTextureRenderTarget2D>(this, Name, RF_Transient);
		}
		Target->RenderTargetFormat = RTF_RGBA8;
		Target->ClearColor = ClearColor;
		Target->TargetGamma = TargetGamma;
		Target->bAutoGenerateMips = false;
		Target->InitAutoFormat(Width, Height);
		Target->UpdateResourceImmediate(true);
	};

	// The RGB target encodes to sRGB; the mask target must not.
	//
	// Written at gamma 1.0 the capture stores linear values in an eight-bit target and saves
	// them as a PNG, which everything downstream reads as sRGB. Measured, rendered luminance
	// then followed albedo as a power law of exponent 2.27 - fitted per channel at 2.30, 1.96
	// and 2.30 - so a scan at albedo 207 rendered to 195 while one at 15 rendered to 1. Every
	// dark surface in the scene had to be given an albedo far from its real one to compensate:
	// eight object tints, a rewritten tabletop texture and a backdrop brightness range.
	//
	// At 2.2 the exponent falls to 1.22, which is the film curve alone, and the albedo the
	// tabletop needs to match the real cloth becomes 64 against a photographed 64.4.
	//
	// It is switched on now, before the surfaces are randomized rather than after, because
	// randomization makes it matter more rather than less. Under the broken encoding a
	// uniformly sampled albedo does not produce a uniform spread of rendered surfaces: below
	// about 60 everything collapses towards black and above about 190 it clips, so the variety
	// would pile up at the two ends. There is also nothing left to re-calibrate - the
	// compensations are about to be replaced by random materials anyway.
	//
	// The mask target stays at 1.0 on pain of corruption: instance ids travel as raw numbers in
	// the red channel, and any encode applied on the way out changes them.
	ConfigureTarget(RgbTarget, TEXT("SW_RgbTarget"), FLinearColor::Black, ImageWidth * RgbSupersampleFactor, ImageHeight * RgbSupersampleFactor, 2.2f);
	ConfigureTarget(MaskTarget, TEXT("SW_MaskTarget"), FLinearColor::Black, ImageWidth, ImageHeight, 1.0f);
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
	// The declared M7 training split is 3000 frames and cannot be produced in pieces: a
	// frame's seed comes from the base seed and its index, so restarting the index at zero
	// for a second batch would reproduce the first batch's frames exactly.
	if (FrameCount < 1 || FrameCount > 5000)
	{
		OutError = TEXT("Batch frame count must lie in [1, 5000]");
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
	// Drawn logarithmically for M7, uniformly for the earlier milestones whose runs must
	// keep reproducing.
	//
	// The tabletop brightness of the real scenes spans 34 to 182 with a median of 60, and a
	// uniform draw cannot reach that shape: rendered luminance grows roughly as the three
	// quarter power of intensity, so uniform intensity piles up at the bright end. A range
	// of 2 to 16 gave a median of 96 against the 60 wanted, and widening it to 34 to reach
	// the bright tail pushed the median to 140. A logarithmic draw puts the median at the
	// geometric mean instead, which is where it needs to be, and still reaches the tail.
	//
	// The same single value is consumed from the stream either way, so this does not shift
	// any placement that follows.
	{
		const float Uniform = Stream.FRandRange(0.0f, 1.0f);
		const bool bLogarithmic = GSWM7CompositionActive
			&& Config.LightIntensityMin > 0.0f
			&& Config.LightIntensityMax > Config.LightIntensityMin;
		Sample.LightIntensity = bLogarithmic
			? Config.LightIntensityMin * FMath::Pow(
				Config.LightIntensityMax / Config.LightIntensityMin, Uniform)
			: FMath::Lerp(Config.LightIntensityMin, Config.LightIntensityMax, Uniform);
	}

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
	if (GSWM7CompositionActive && GSWM7Pattern.bValid)
	{
		const FM7CompositionPattern& Pattern = GSWM7Pattern;
		TArray<int32> AssignedClassIds;
		int32 TotalObjects = 0;
		int32 PrimaryObjects = 0;
		ComputeM7ClassAssignment(Pattern, Sample.FrameIndex, AssignedClassIds, TotalObjects, PrimaryObjects);

		const float AzimuthRadians = FMath::DegreesToRadians(Sample.CameraAzimuthDegrees);
		const FVector ScreenRight(-FMath::Sin(AzimuthRadians), FMath::Cos(AzimuthRadians), 0.0f);
		const FVector ViewDepth(FMath::Cos(AzimuthRadians), FMath::Sin(AzimuthRadians), 0.0f);

		// Objects are arranged as a tabletop cluster rather than the single row M6 used.
		// A row does not scale: seven objects of 10-20 cm cannot fit across the visible
		// width, and M6's per-rank depth offset reached 66 cm at seven objects, pushing
		// the outermost object behind a camera standing 62-78 cm away.
		//
		// Both extents are therefore bounded in absolute terms and divided among the
		// grid steps. The bounds are conservative against the narrowest framing: at the
		// closest camera distance and 55 degrees horizontal field of view the visible
		// half-width is about 32 cm, so +/-16 cm of centres leaves room for object size.
		// A fourth profile places objects almost on one line of sight at widely separated
		// depths, so a small object appears in front of or on top of a large one and their
		// boxes nest. Measured against the real calibration population, 16.6% of real
		// objects have their box more than half covered by another object's box; ours had
		// 2.1%, because every profile above spreads objects sideways. Eighty-one percent of
		// real scissors sit inside a sugar box's box, and the detector calls them a sugar
		// box 31 times in 75 - it has never been shown one object resting on another.
		const int32 CrowdingProfile = Sample.FrameIndex % 4;
		// The two axes pull in opposite directions on purpose. Lateral spacing is the
		// crowding lever: side-by-side objects overlap partially, which is what fills
		// the 10-35% and 35-70% bands. Depth spacing is the safety lever: rows far
		// enough apart stop a tall object hiding a short one completely.
		//
		// Lateral spacing can be aggressive because the repair pass below guarantees no
		// object ends up buried: crowd first, then rescue whatever the crowding buried.
		// Without that safety net the same spacing produced 15.8% of instances above the
		// 70% occlusion ceiling.
		const float BaseLateralSpacingCm =
			CrowdingProfile == 0 ? 11.0f : (CrowdingProfile == 1 ? 8.0f : (CrowdingProfile == 2 ? 5.5f : 2.0f));
		const float BaseDepthSpacingCm =
			CrowdingProfile == 0 ? 16.0f : (CrowdingProfile == 1 ? 13.0f : (CrowdingProfile == 2 ? 10.0f : 18.0f));
		const float LateralJitterCm =
			CrowdingProfile == 0 ? 1.5f : (CrowdingProfile == 1 ? 1.0f : (CrowdingProfile == 2 ? 0.75f : 2.5f));
		const float MaxRowWidthCm = 32.0f;
		// Depth carries the crowding budget rather than width: widening the row pushes
		// the outermost object out of the narrowest framing, while separating the rows
		// front-to-back reduces the total occlusion that buried small flat objects
		// behind the tall pitcher and cleanser in the first pilot.
		const float MaxDepthSpreadCm = 28.0f;

		const int32 Columns = FMath::Max(1, FMath::CeilToInt(FMath::Sqrt(static_cast<float>(TotalObjects))));
		const int32 Rows = FMath::Max(1, FMath::DivideAndRoundUp(TotalObjects, Columns));
		const float LateralSpacingCm = FMath::Min(
			BaseLateralSpacingCm, MaxRowWidthCm / static_cast<float>(FMath::Max(1, Columns - 1)));
		const float DepthSpacingCm = FMath::Min(
			BaseDepthSpacingCm, MaxDepthSpreadCm / static_cast<float>(FMath::Max(1, Rows - 1)));

		TMap<int32, int32> ObjectIndexByClassId;
		for (int32 ObjectIndex = 0; ObjectIndex < CaptureObjects.Num(); ++ObjectIndex)
		{
			ObjectIndexByClassId.Add(CaptureObjects[ObjectIndex].ClassId, ObjectIndex);
		}

		// Pass one: fix each object's orientation and measure how tall it stands.
		//
		// Depth spacing alone cannot stop a tall object burying a flat one. The camera
		// sits about 30-42 cm high looking at a point 8-14 cm high from roughly 70 cm,
		// an elevation near 20 degrees, so a 24 cm pitcher occludes everything within
		// 24/tan(20) = 66 cm behind it. The first pilot lost a gelatin box completely
		// that way. Ordering by height instead of spacing further is what actually
		// fixes it, and it is also how a person would arrange a table.
		struct FM7PlacedObject
		{
			int32 ObjectIndex = INDEX_NONE;
			AActor* Actor = nullptr;
			FRotator Rotation = FRotator::ZeroRotator;
			float HeightCm = 0.0f;
			float LateralJitter = 0.0f;
			float DepthJitter = 0.0f;
			// Index in Placed of the object this one rests on, or INDEX_NONE. A stacked
			// pair is exempt from the intersection pass below: it overlaps in plan view on
			// purpose, which is the whole point, and it is separated in Z instead.
			int32 RestsOnRank = INDEX_NONE;
		};

		TArray<FM7PlacedObject> Placed;
		Placed.Reserve(AssignedClassIds.Num());
		TSet<int32> ActiveObjectIndices;
		for (int32 Rank = 0; Rank < AssignedClassIds.Num(); ++Rank)
		{
			const int32* FoundIndex = ObjectIndexByClassId.Find(AssignedClassIds[Rank]);
			if (FoundIndex == nullptr)
			{
				continue;
			}
			const int32 ObjectIndex = *FoundIndex;
			AActor* ObjectActor = CaptureObjects[ObjectIndex].Actor;
			if (!IsValid(ObjectActor))
			{
				continue;
			}
			ActiveObjectIndices.Add(ObjectIndex);
			ObjectActor->SetActorHiddenInGame(false);

			// Seeded by registry index, not by grid rank, so an object's orientation and
			// jitter do not change when height ordering moves it to another cell.
			FRandomStream ObjectStream(DeriveFrameSeed(Sample.FrameSeed, ObjectIndex + 101));
			FM7PlacedObject Entry;
			Entry.ObjectIndex = ObjectIndex;
			Entry.Actor = ObjectActor;
			Entry.LateralJitter = ObjectStream.FRandRange(-LateralJitterCm, LateralJitterCm);
			Entry.DepthJitter = ObjectStream.FRandRange(-1.0f, 1.0f);
			// One of this object's own stable resting orientations, then a free spin about
			// the vertical. The yaw is applied in world space and the resting rotation in
			// mesh space, so the object turns on the table rather than about its own tilted
			// axis, which is what would happen if the two were composed the other way round.
			const TArray<FM7RestingPose>* ClassPoses =
				GSWM7RestingPoses.ByClassName.Find(CaptureObjects[ObjectIndex].ClassName);
			const int32 PoseCount = ClassPoses != nullptr ? ClassPoses->Num() : 0;
			int32 OrientationIndex = 0;
			if (PoseCount > 0)
			{
				float WeightTotal = 0.0f;
				for (const FM7RestingPose& Pose : *ClassPoses)
				{
					WeightTotal += Pose.Weight;
				}
				if (WeightTotal > 0.0f)
				{
					float Draw = ObjectStream.FRandRange(0.0f, WeightTotal);
					for (int32 Index = 0; Index < PoseCount; ++Index)
					{
						Draw -= (*ClassPoses)[Index].Weight;
						if (Draw <= 0.0f)
						{
							OrientationIndex = Index;
							break;
						}
						OrientationIndex = Index;
					}
				}
				else
				{
					OrientationIndex = ObjectStream.RandRange(0, PoseCount - 1);
				}
			}
			const FQuat RestingQuat = PoseCount > 0
				? FQuat::FindBetweenNormals((*ClassPoses)[OrientationIndex].UpAxisMesh, FVector::UpVector)
				: FQuat::Identity;
			const float YawDegrees = ObjectStream.FRandRange(
				BatchRandomization.ObjectYawMinDegrees, BatchRandomization.ObjectYawMaxDegrees);
			const FQuat YawQuat(FVector::UpVector, FMath::DegreesToRadians(YawDegrees));
			Entry.Rotation = (YawQuat * RestingQuat).Rotator();

			ObjectActor->SetActorRotation(Entry.Rotation, ETeleportType::TeleportPhysics);
			FVector BoundsOrigin = FVector::ZeroVector;
			FVector BoundsExtent = FVector::ZeroVector;
			ObjectActor->GetActorBounds(false, BoundsOrigin, BoundsExtent);
			Entry.HeightCm = BoundsExtent.Z * 2.0f;
			Placed.Add(Entry);
		}

		// Shortest to the front row, tallest to the back. Registry index breaks ties so
		// the order is deterministic for equal heights.
		Placed.Sort([](const FM7PlacedObject& Left, const FM7PlacedObject& Right)
		{
			if (Left.HeightCm != Right.HeightCm)
			{
				return Left.HeightCm < Right.HeightCm;
			}
			return Left.ObjectIndex < Right.ObjectIndex;
		});

		// Shuffle inside each row so the arrangement is not a strict height gradient
		// across columns as well, which would be an easy shortcut for a detector.
		FRandomStream RowStream(DeriveFrameSeed(Sample.FrameSeed, 7717));
		for (int32 RowStart = 0; RowStart < Placed.Num(); RowStart += Columns)
		{
			const int32 RowEnd = FMath::Min(RowStart + Columns, Placed.Num());
			for (int32 Index = RowEnd - 1; Index > RowStart; --Index)
			{
				const int32 Swap = RowStream.RandRange(RowStart, Index);
				Placed.Swap(Index, Swap);
			}
		}

		// Pass two: place each object in its grid cell and re-seat it on the tabletop.
		for (int32 Rank = 0; Rank < Placed.Num(); ++Rank)
		{
			const FM7PlacedObject& Entry = Placed[Rank];
			const int32 Column = Rank % Columns;
			const int32 Row = Rank / Columns;
			const float CentredColumn = static_cast<float>(Column) - 0.5f * static_cast<float>(Columns - 1);
			const float CentredRow = static_cast<float>(Row) - 0.5f * static_cast<float>(Rows - 1);
			// Row stagger was measured and rejected: offsetting alternate rows by half a
			// column cut the severe band from 3.9% to 3.2% but pushed the 0-10% band from
			// 0.599 to 0.624, over its 0.60 ceiling. Recorded here so it is not retried
			// blind.
			const float AlongScreenCm = CentredColumn * LateralSpacingCm + Entry.LateralJitter;
			// Negative depth moves an object toward the camera, so the first grid row is
			// nearest and the taller rows stand behind it.
			const float AlongDepthCm = -CentredRow * DepthSpacingCm + Entry.DepthJitter;
			FVector ObjectLocation = Sample.ObjectLocation + ScreenRight * AlongScreenCm + ViewDepth * AlongDepthCm;
			ObjectLocation.Z = Sample.ObjectLocation.Z;
			Entry.Actor->SetActorLocationAndRotation(
				ObjectLocation,
				Entry.Rotation,
				false,
				nullptr,
				ETeleportType::TeleportPhysics);

			// A pivot placed at the upright bottom centre no longer touches the table
			// once the object is tipped onto another face.
			FVector BoundsOrigin = FVector::ZeroVector;
			FVector BoundsExtent = FVector::ZeroVector;
			Entry.Actor->GetActorBounds(false, BoundsOrigin, BoundsExtent);
			const float LowestZ = BoundsOrigin.Z - BoundsExtent.Z;
			ObjectLocation.Z += Sample.ObjectLocation.Z - LowestZ;
			Entry.Actor->SetActorLocation(ObjectLocation, false, nullptr, ETeleportType::TeleportPhysics);
		}

		// Pass two and a half: put a small flat object on top of a large one.
		//
		// Real scenes stack. Measured on the real calibration population, 16.6% of objects
		// have their box more than half covered by another object's box, against 2.1% of
		// ours, and 81% of real scissors sit inside a sugar box's box - they are lying on
		// it. The detector calls them a sugar box 31 times in 75, having never been shown
		// one object resting on another.
		//
		// Crowding alone could not produce this and the reason is pass three: it forbids
		// any pair whose plan-view bounds overlap, which is exactly what stacking is. A
		// stacked pair is therefore recorded and skipped there rather than pushed apart.
		// Every frame, not one in four. The arithmetic decides it: the real population has
		// 16.6% of objects with their box more than half covered, and at 4.6 objects per
		// frame one stacked pair in every fourth frame cannot exceed about 5% however well
		// it is placed. This was implemented twice before that sum was done.
		if (Placed.Num() >= 2)
		{
			FRandomStream StackStream(DeriveFrameSeed(Sample.FrameSeed, 7717));
			// Up to two pairs, because one is not enough to reach the target rate: at 4.6
			// objects per frame a single rider is about 8% of instances and the real
			// population sits at 16.6%.
			const int32 StackAttempts = Placed.Num() >= 5 ? 2 : 1;
			TSet<int32> Used;
			for (int32 Attempt = 0; Attempt < StackAttempts; ++Attempt)
			{
				int32 BaseRank = INDEX_NONE, RiderRank = INDEX_NONE;
				float BestBaseScore = -1.0f, NarrowestArea = TNumericLimits<float>::Max();
				float WidestArea = 0.0f;
				for (int32 Rank = 0; Rank < Placed.Num(); ++Rank)
				{
					if (Used.Contains(Rank))
					{
						continue;
					}
					FVector Origin, Extent;
					Placed[Rank].Actor->GetActorBounds(false, Origin, Extent);
					const float PlanArea = 4.0f * Extent.X * Extent.Y;
					// Flattest broad object, not merely the widest: choosing by footprint
					// alone picks the pitcher and the cleanser, which are broad because they
					// are tall, and a rider perched on one appears above it rather than
					// within its outline. A low wide base with the camera thirty degrees
					// above puts the rider inside the base's box, which is what 81% of real
					// scissors do on their sugar box.
					const float Score = PlanArea / FMath::Max(2.0f * Extent.Z, 1.0f);
					if (Score > BestBaseScore) { BestBaseScore = Score; BaseRank = Rank; WidestArea = PlanArea; }
					if (PlanArea < NarrowestArea) { NarrowestArea = PlanArea; RiderRank = Rank; }
				}
				if (BaseRank == INDEX_NONE || RiderRank == INDEX_NONE || BaseRank == RiderRank
					|| NarrowestArea * 2.0f >= WidestArea)
				{
					break;
				}
				FVector BaseOrigin, BaseExtent, RiderOrigin, RiderExtent;
				Placed[BaseRank].Actor->GetActorBounds(false, BaseOrigin, BaseExtent);
				Placed[RiderRank].Actor->GetActorBounds(false, RiderOrigin, RiderExtent);
				const float FreeX = FMath::Max(0.0f, BaseExtent.X - RiderExtent.X);
				const float FreeY = FMath::Max(0.0f, BaseExtent.Y - RiderExtent.Y);
				const FVector RiderLocation = Placed[RiderRank].Actor->GetActorLocation();
				const FVector Target(
					BaseOrigin.X + StackStream.FRandRange(-FreeX, FreeX),
					BaseOrigin.Y + StackStream.FRandRange(-FreeY, FreeY),
					RiderLocation.Z + (BaseOrigin.Z + BaseExtent.Z) - (RiderOrigin.Z - RiderExtent.Z));
				Placed[RiderRank].Actor->SetActorLocation(
					Target, false, nullptr, ETeleportType::TeleportPhysics);
				Placed[RiderRank].RestsOnRank = BaseRank;
				Used.Add(BaseRank);
				Used.Add(RiderRank);
			}
		}

		// Pass three: objects may not intersect.
		//
		// Nothing previously enforced this, and squeezing lateral spacing to raise the
		// occlusion bands drove objects straight through each other: 90% of pilot frames
		// held at least one intersecting pair and 47.6% of all pairs overlapped. The
		// occlusion numbers were being satisfied by geometry that cannot exist.
		//
		// Separation is computed from world-space bounds rather than physics queries,
		// which do not work from inside this call. A world axis-aligned box already
		// accounts for the applied rotation and encloses the mesh, so non-overlapping
		// boxes guarantee non-intersecting meshes.
		{
			// Pairwise pushes oscillate: resolving A against B can drive B into C. Area is
			// not the constraint — seven objects occupy about 27% of the allowed region on
			// average — so the relaxation only needs enough rounds to settle.
			const int32 SeparationRounds = 64;
			const float SeparationMarginCm = 0.6f;
			const float LateralLimitCm = 0.5f * MaxRowWidthCm + LateralSpacingCm;

			for (int32 Round = 0; Round < SeparationRounds; ++Round)
			{
				bool bSeparatedAnything = false;
				for (int32 First = 0; First < Placed.Num(); ++First)
				{
					for (int32 Second = First + 1; Second < Placed.Num(); ++Second)
					{
						if (Placed[First].RestsOnRank == Second || Placed[Second].RestsOnRank == First)
						{
							continue;  // stacked on purpose; separated in Z, not in plan
						}
						FVector FirstOrigin, FirstExtent, SecondOrigin, SecondExtent;
						Placed[First].Actor->GetActorBounds(false, FirstOrigin, FirstExtent);
						Placed[Second].Actor->GetActorBounds(false, SecondOrigin, SecondExtent);

						const float DeltaX = SecondOrigin.X - FirstOrigin.X;
						const float DeltaY = SecondOrigin.Y - FirstOrigin.Y;
						const float OverlapX =
							(FirstExtent.X + SecondExtent.X + SeparationMarginCm) - FMath::Abs(DeltaX);
						const float OverlapY =
							(FirstExtent.Y + SecondExtent.Y + SeparationMarginCm) - FMath::Abs(DeltaY);
						if (OverlapX <= 0.0f || OverlapY <= 0.0f)
						{
							continue;  // already apart on at least one axis
						}

						// Push along the axis of least penetration: the smallest move that
						// resolves the intersection disturbs the declared layout least.
						FVector Push = FVector::ZeroVector;
						if (OverlapX <= OverlapY)
						{
							Push.X = 0.5f * OverlapX * (DeltaX >= 0.0f ? 1.0f : -1.0f);
						}
						else
						{
							Push.Y = 0.5f * OverlapY * (DeltaY >= 0.0f ? 1.0f : -1.0f);
						}

						auto MoveWithinScene = [&](int32 Index, const FVector& Offset)
						{
							AActor* Actor = Placed[Index].Actor;
							FVector Candidate = Actor->GetActorLocation() + Offset;
							const FVector FromCentre = Candidate - Sample.ObjectLocation;
							const float Lateral = static_cast<float>(
								FVector::DotProduct(FromCentre, ScreenRight));
							const float Depth = static_cast<float>(
								FVector::DotProduct(FromCentre, ViewDepth));
							const float ClampedLateral = FMath::Clamp(Lateral, -LateralLimitCm, LateralLimitCm);
							const float ClampedDepth = FMath::Clamp(Depth, -MaxDepthSpreadCm, MaxDepthSpreadCm);
							Candidate = Sample.ObjectLocation
								+ ScreenRight * ClampedLateral
								+ ViewDepth * ClampedDepth;
							Candidate.Z = Actor->GetActorLocation().Z;
							Actor->SetActorLocation(
								Candidate, false, nullptr, ETeleportType::TeleportPhysics);
						};
						MoveWithinScene(First, -Push);
						MoveWithinScene(Second, Push);
						bSeparatedAnything = true;
					}
				}
				if (!bSeparatedAnything)
				{
					break;
				}
			}
		}

		// Pass four: put the riders back on their bases.
		//
		// Pass three moves objects in plan view to resolve intersections, and it can move a
		// base out from under whatever is standing on it. Re-seating afterwards is cheaper
		// and more reliable than trying to keep the pair rigid through the relaxation.
		for (int32 Rank = 0; Rank < Placed.Num(); ++Rank)
		{
			const int32 BaseRank = Placed[Rank].RestsOnRank;
			if (BaseRank == INDEX_NONE || !Placed.IsValidIndex(BaseRank))
			{
				continue;
			}
			FVector BaseOrigin, BaseExtent, RiderOrigin, RiderExtent;
			Placed[BaseRank].Actor->GetActorBounds(false, BaseOrigin, BaseExtent);
			Placed[Rank].Actor->GetActorBounds(false, RiderOrigin, RiderExtent);
			const FVector RiderLocation = Placed[Rank].Actor->GetActorLocation();
			const float FreeX = FMath::Max(0.0f, BaseExtent.X - RiderExtent.X);
			const float FreeY = FMath::Max(0.0f, BaseExtent.Y - RiderExtent.Y);
			const FVector Target(
				FMath::Clamp(RiderLocation.X, BaseOrigin.X - FreeX, BaseOrigin.X + FreeX),
				FMath::Clamp(RiderLocation.Y, BaseOrigin.Y - FreeY, BaseOrigin.Y + FreeY),
				RiderLocation.Z + (BaseOrigin.Z + BaseExtent.Z) - (RiderOrigin.Z - RiderExtent.Z));
			Placed[Rank].Actor->SetActorLocation(
				Target, false, nullptr, ETeleportType::TeleportPhysics);
		}

		// A placement-time occlusion repair pass was attempted here and removed.
		// It predicted occlusion first from projected bounding boxes, then from ray casts
		// against the mesh triangles. The ray version never ran: every trace issued from
		// inside this call missed, with zero amodal samples for every object in every frame,
		// while the same query from editor Python hit face 5900 of the cracker box. The
		// declared occlusion bands are met by placement alone; see EXPERIMENTS.md E-015.

		for (int32 ObjectIndex = 0; ObjectIndex < CaptureObjects.Num(); ++ObjectIndex)
		{
			if (!ActiveObjectIndices.Contains(ObjectIndex) && IsValid(CaptureObjects[ObjectIndex].Actor))
			{
				CaptureObjects[ObjectIndex].Actor->SetActorHiddenInGame(true);
			}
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
		ApplyM7Backdrop(
			FindM7BackdropActor(GetWorld()),
			Sample,
			DeriveFrameSeed(Sample.FrameSeed, 9311),
			GSWM7BackdropSample);
		ApplyM7Ambient(GetWorld(), DeriveFrameSeed(Sample.FrameSeed, 4127));
		ApplyM7Surfaces(GetWorld(), DeriveFrameSeed(Sample.FrameSeed, 5813), GSWM7SurfaceSample);
		ApplyM7Distractors(GetWorld(), Sample, DeriveFrameSeed(Sample.FrameSeed, 6427));
		return;
	}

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
	ApplyM7Backdrop(
		FindM7BackdropActor(GetWorld()),
		Sample,
		DeriveFrameSeed(Sample.FrameSeed, 9311),
		GSWM7BackdropSample);
	ApplyM7Ambient(GetWorld(), DeriveFrameSeed(Sample.FrameSeed, 4127));
	ApplyM7Surfaces(GetWorld(), DeriveFrameSeed(Sample.FrameSeed, 5813), GSWM7SurfaceSample);
	ApplyM7Distractors(GetWorld(), Sample, DeriveFrameSeed(Sample.FrameSeed, 6427));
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
	const bool bM7Composition = IsM7OutputDirectory(OutputDirectory);
	Root->SetStringField(TEXT("placement_policy"), bM7Composition
		? TEXT("declared_composition_pattern_v1")
		: (CaptureObjects.Num() == 1
			? TEXT("single_object_uniform_xy_yaw")
			: TEXT("rotating_three_object_measured_occlusion_v4")));
	const bool bM6DomainRandomized = IsM6DomainOutputDirectory(OutputDirectory);
	Root->SetStringField(TEXT("renderer_variant"), bM7Composition
		? TEXT("m7_twenty_one_class_v1")
		: (bM6DomainRandomized ? TEXT("domain_randomized_v4") : TEXT("narrow_v1")));
	if (bM7Composition && GSWM7Pattern.bValid)
	{
		TSharedRef<FJsonObject> Composition = MakeShared<FJsonObject>();
		Composition->SetStringField(TEXT("dataset_spec"), GSWM7Pattern.SpecPath);
		Composition->SetNumberField(TEXT("pattern_period"), GSWM7Pattern.Period);
		Composition->SetNumberField(TEXT("primary_objects_per_period"), GSWM7Pattern.PrimaryPerPeriod);
		Composition->SetNumberField(TEXT("secondary_objects_per_period"), GSWM7Pattern.SecondaryPerPeriod);
		Composition->SetNumberField(TEXT("minimum_orientations_per_class_declared"),
			GSWM7Pattern.OrientationsPerClass);
		Composition->SetStringField(TEXT("class_cursor_policy"),
			TEXT("continuous_cyclic_walk_with_closed_form_random_access"));
		// The declared minimum above is what the specification asks for. What was actually
		// available is a property of each mesh, and a class with one stable resting pose has
		// one however many the specification wants, so both are recorded rather than one
		// standing in for the other.
		if (GSWM7RestingPoses.bValid)
		{
			TSharedRef<FJsonObject> Poses = MakeShared<FJsonObject>();
			Poses->SetStringField(TEXT("config"), GSWM7RestingPoses.ConfigPath);
			TSharedRef<FJsonObject> Counts = MakeShared<FJsonObject>();
			for (const TPair<FString, TArray<FM7RestingPose>>& Pair : GSWM7RestingPoses.ByClassName)
			{
				Counts->SetNumberField(Pair.Key, Pair.Value.Num());
			}
			Poses->SetObjectField(TEXT("stable_poses_per_class"), Counts);
			Composition->SetObjectField(TEXT("resting_pose_policy"), Poses);
		}
		Root->SetObjectField(TEXT("composition_policy"), Composition);
	}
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
	const bool bM7Composition = IsM7OutputDirectory(AbsoluteDirectory);
	FM7CompositionPattern M7Pattern;
	FM7BackdropConfig M7BackdropConfig;
	FM7AmbientConfig M7AmbientConfig;
	if (bM7Composition)
	{
		if (!IsM7BaseSeed(BaseSeed))
		{
			OutError = TEXT("M7 composition requires base seed 710001/720001/730001 and an "
				"output below Saved/SyntheticWorkbench/M7/twenty_one_class_v1");
			return false;
		}
		FString PatternError;
		if (!LoadM7CompositionPattern(FPaths::ProjectDir(), M7Pattern, PatternError))
		{
			OutError = PatternError;
			return false;
		}
		// Same rule as the backdrop below: a missing pose table fails the run rather than
		// falling back to the uniform three orientations, because a silent fallback would
		// produce a dataset indistinguishable from the old one except in its results.
		FString RestingPoseError;
		if (!LoadM7RestingPoses(FPaths::ProjectDir(), GSWM7RestingPoses, RestingPoseError))
		{
			OutError = RestingPoseError;
			return false;
		}
		// A missing or malformed backdrop config fails the run rather than quietly
		// generating against a void, which is the M6 condition this milestone exists to
		// correct.
		FString BackdropError;
		if (!LoadM7BackdropConfig(FPaths::ProjectDir(), M7BackdropConfig, BackdropError))
		{
			OutError = BackdropError;
			return false;
		}
		FString SurfaceError;
		if (!LoadM7SurfaceConfig(FPaths::ProjectDir(), GSWM7Surfaces, SurfaceError))
		{
			OutError = SurfaceError;
			return false;
		}
		FString DistractorError;
		if (!LoadM7DistractorConfig(FPaths::ProjectDir(), GSWM7Distractors, DistractorError))
		{
			OutError = DistractorError;
			return false;
		}
		FString AmbientError;
		if (!LoadM7AmbientConfig(FPaths::ProjectDir(), M7AmbientConfig, AmbientError))
		{
			OutError = AmbientError;
			return false;
		}
		// Every class the pattern can issue must exist in the live registry, otherwise
		// the realized composition would silently differ from the declared one and the
		// dataset audit would reject the whole run after generation.
		TSet<int32> RegisteredClassIds;
		for (const FSWCaptureObject& Entry : CaptureObjects)
		{
			RegisteredClassIds.Add(Entry.ClassId);
		}
		TArray<int32> RequiredClassIds = M7Pattern.PrimaryClassIds;
		RequiredClassIds.Append(M7Pattern.SecondaryClassIds);
		for (const int32 ClassId : RequiredClassIds)
		{
			if (!RegisteredClassIds.Contains(ClassId))
			{
				OutError = FString::Printf(
					TEXT("M7 composition needs class %d but the capture registry does not "
						"contain it; import the remaining YCB objects first"), ClassId);
				return false;
			}
		}
		int32 LargestScene = 0;
		for (const int32 Total : M7Pattern.TotalObjects)
		{
			LargestScene = FMath::Max(LargestScene, Total);
		}
		if (LargestScene > CaptureObjects.Num())
		{
			OutError = FString::Printf(
				TEXT("M7 composition asks for %d objects in one frame but only %d are registered"),
				LargestScene, CaptureObjects.Num());
			return false;
		}
	}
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
	const FM7CompositionPattern OriginalM7Pattern = GSWM7Pattern;
	const bool bOriginalM7CompositionActive = GSWM7CompositionActive;
	const FM7BackdropConfig OriginalM7Backdrop = GSWM7Backdrop;
	const FM7AmbientConfig OriginalM7Ambient = GSWM7Ambient;
	GSWM7Pattern = M7Pattern;
	GSWM7CompositionActive = bM7Composition;
	GSWM7Backdrop = M7BackdropConfig;
	GSWM7Ambient = M7AmbientConfig;
	ON_SCOPE_EXIT
	{
		GSWM7Pattern = OriginalM7Pattern;
		GSWM7CompositionActive = bOriginalM7CompositionActive;
		GSWM7Backdrop = OriginalM7Backdrop;
		GSWM7BackdropSample = FM7BackdropSample();
		GSWM7Ambient = OriginalM7Ambient;
		GSWM7AmbientIntensity = -1.0f;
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
	const int32 FrameIndexOffset = ParseFrameIndexOffset(AbsoluteDirectory);
	for (int32 Step = 0; Step < FrameCount; ++Step)
	{
		const int32 FrameIndex = FrameIndexOffset + Step;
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
			// The object is outside the frame, which is an outcome rather than a fault.
			//
			// It never arose while the camera rendered at 55 to 68 degrees, because that
			// frustum was wide enough to hold the whole placement area. At the real camera's
			// 33.4 degrees an object at the edge of that area occasionally falls out of it -
			// once in 379 frames on the first run - and failing the batch there would stop a
			// 4,200-frame generation about eleven times for scenes that are perfectly valid.
			//
			// Recorded with zero visible and zero amodal pixels, which is what it is. The
			// annotation pipeline already excludes an instance with no visible pixels, the
			// audit counts it, and the composition plan's expected count is reconciled against
			// that count rather than against the number of placements.
			FInstanceVisibilityMeasurement& OutOfFrame = VisibilityMeasurements.AddDefaulted_GetRef();
			OutOfFrame.InstanceId = Entry.InstanceId;
			OutOfFrame.ClassId = Entry.ClassId;
			OutOfFrame.ClassName = Entry.ClassName;
			OutOfFrame.VisiblePixelCount = 0;
			OutOfFrame.AmodalPixelCount = 0;
			OutOfFrame.SilhouettePeakValue = 0;
			OutOfFrame.SilhouetteThresholdValue = 0;
			continue;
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
		// Measured world bounds, so an external audit can test whether two objects
		// intersect without re-deriving a footprint from the pivot and the registry size.
		// That derivation is wrong for a tipped object: the pivot sits at the upright
		// bottom centre, which ends up at the edge of the footprint once the object is
		// laid on its side.
		FVector BoundsOrigin = FVector::ZeroVector;
		FVector BoundsExtent = FVector::ZeroVector;
		Entry.Actor->GetActorBounds(false, BoundsOrigin, BoundsExtent);
		Object->SetArrayField(TEXT("world_bounds_origin_cm"), VectorToJson(BoundsOrigin));
		Object->SetArrayField(TEXT("world_bounds_extent_cm"), VectorToJson(BoundsExtent));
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

		if (GSWM7CompositionActive && GSWM7Pattern.bValid)
		{
			// The realized composition is recorded per frame so the external audit
			// compares generated data against the declared pattern rather than
			// against the generator's own opinion of what it did.
			TArray<int32> AssignedClassIds;
			int32 TotalObjects = 0;
			int32 PrimaryObjects = 0;
			ComputeM7ClassAssignment(
				GSWM7Pattern, Sample->FrameIndex, AssignedClassIds, TotalObjects, PrimaryObjects);
			TSharedRef<FJsonObject> Composition = MakeShared<FJsonObject>();
			Composition->SetNumberField(TEXT("total_objects"), TotalObjects);
			Composition->SetNumberField(TEXT("primary_objects"), PrimaryObjects);
			Composition->SetNumberField(TEXT("secondary_objects"), TotalObjects - PrimaryObjects);
			Composition->SetNumberField(TEXT("pattern_slot"), Sample->FrameIndex % GSWM7Pattern.Period);
			Composition->SetNumberField(TEXT("crowding_profile"), Sample->FrameIndex % 3);
			TArray<TSharedPtr<FJsonValue>> ClassIdValues;
			for (const int32 ClassId : AssignedClassIds)
			{
				ClassIdValues.Add(MakeShared<FJsonValueNumber>(ClassId));
			}
			Composition->SetArrayField(TEXT("class_ids"), ClassIdValues);
			Randomization->SetObjectField(TEXT("composition"), Composition);
		}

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

		if (GSWM7AmbientIntensity >= 0.0f)
		{
			TSharedRef<FJsonObject> AmbientSample = MakeShared<FJsonObject>();
			AmbientSample->SetNumberField(
				TEXT("sky_light_intensity"), QuantizeMetadataValue(GSWM7AmbientIntensity));
			Randomization->SetObjectField(TEXT("ambient"), AmbientSample);
		}

		if (GSWM7BackdropSample.bApplied)
		{
			TSharedRef<FJsonObject> BackdropSample = MakeShared<FJsonObject>();
			BackdropSample->SetNumberField(TEXT("texture_index"), GSWM7BackdropSample.TextureIndex);
			BackdropSample->SetStringField(TEXT("texture"), GSWM7BackdropSample.TexturePath);
			BackdropSample->SetNumberField(
				TEXT("distance_cm"), QuantizeMetadataValue(GSWM7BackdropSample.DistanceCm));
			BackdropSample->SetNumberField(
				TEXT("subtended_degrees"),
				QuantizeMetadataValue(GSWM7BackdropSample.SubtendedDegrees));
			BackdropSample->SetNumberField(
				TEXT("yaw_offset_degrees"), QuantizeMetadataValue(GSWM7BackdropSample.YawOffsetDegrees));
			BackdropSample->SetNumberField(
				TEXT("brightness"), QuantizeMetadataValue(GSWM7BackdropSample.Brightness));
			Randomization->SetObjectField(TEXT("backdrop"), BackdropSample);
		}

		if (GSWM7SurfaceSample.TableMaterialIndex != INDEX_NONE)
		{
			// Which surface the frame actually drew, so a run can be audited for the spread it
			// produced rather than the spread the config asks for.
			TSharedRef<FJsonObject> SurfaceSample = MakeShared<FJsonObject>();
			SurfaceSample->SetNumberField(
				TEXT("table_material_index"), GSWM7SurfaceSample.TableMaterialIndex);
			SurfaceSample->SetStringField(
				TEXT("table_material"), GSWM7SurfaceSample.TableMaterialPath);
			SurfaceSample->SetNumberField(
				TEXT("table_tint"), QuantizeMetadataValue(GSWM7SurfaceSample.Tint));
			Randomization->SetObjectField(TEXT("surfaces"), SurfaceSample);
		}

		// How many unlabelled distractors the frame carried, so a run can be audited for the
		// clutter it actually produced.
		Randomization->SetNumberField(TEXT("distractors_visible"), GSWM7DistractorsVisible);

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

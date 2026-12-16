export type VideoType = "Meta Ad" | "Brand Film";
export type ReviewMode = "standard" | "quick_scan";

export type AssetCategory =
  | "Main video"
  | "Approved script"
  | "Product reference images"
  | "Character reference sheets"
  | "Location reference sheets"
  | "Brand guidelines"
  | "Other supporting materials";

export type ReviewAsset = {
  id: string;
  file: File;
};

export type ReviewFormData = {
  videoType: VideoType | null;
  reviewMode: ReviewMode;
  projectName: string;
  objective: string;
  audience: string;
  platform: string;
  country: string;
  language: string;
  productionStage: string;
  creativeBrief: string;
  assets: Record<AssetCategory, ReviewAsset[]>;
};

export type ReviewSubmission = Omit<ReviewFormData, "assets"> & {
  assets: Record<AssetCategory, File[]>;
};

export const ASSET_CATEGORIES: AssetCategory[] = [
  "Main video",
  "Approved script",
  "Product reference images",
  "Character reference sheets",
  "Location reference sheets",
  "Brand guidelines",
  "Other supporting materials",
];

export function createInitialReviewFormData(): ReviewFormData {
  return {
    videoType: null,
    reviewMode: "standard",
    projectName: "",
    objective: "",
    audience: "",
    platform: "",
    country: "",
    language: "",
    productionStage: "",
    creativeBrief: "",
    assets: {
      "Main video": [],
      "Approved script": [],
      "Product reference images": [],
      "Character reference sheets": [],
      "Location reference sheets": [],
      "Brand guidelines": [],
      "Other supporting materials": [],
    },
  };
}

export function toReviewSubmission(data: ReviewFormData): ReviewSubmission {
  return {
    ...data,
    assets: Object.fromEntries(
      ASSET_CATEGORIES.map((category) => [
        category,
        data.assets[category].map(({ file }) => file),
      ]),
    ) as Record<AssetCategory, File[]>,
  };
}

export function hasReviewFormContent(data: ReviewFormData): boolean {
  return Boolean(
    data.videoType ||
      data.projectName.trim() ||
      data.objective.trim() ||
      data.audience.trim() ||
      data.platform.trim() ||
      data.country.trim() ||
      data.language.trim() ||
      data.productionStage ||
      data.creativeBrief.trim() ||
      ASSET_CATEGORIES.some((category) => data.assets[category].length > 0),
  );
}

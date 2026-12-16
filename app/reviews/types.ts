export const VIDEO_TYPES = [
  { id: "meta_ad", label: "Meta Ad" },
  { id: "organic_reel", label: "Organic Reel" },
  { id: "ugc_ad", label: "UGC-style Ad" },
  { id: "youtube_ad", label: "YouTube Ad" },
  { id: "product_demo", label: "Product / Demo Video" },
  { id: "brand_film", label: "Brand Film" },
  { id: "feature_film", label: "Feature Film" },
  { id: "trailer", label: "Trailer / Teaser" },
  { id: "d2c_product_commercial", label: "D2C Product Commercial" },
  { id: "corporate_b2b_film", label: "Corporate / B2B Film" },
  { id: "education_training", label: "Education / Training" },
  { id: "documentary_testimonial", label: "Documentary / Testimonial" },
  { id: "vertical_episodic_fiction", label: "Vertical Episodic Fiction" },
  { id: "recruitment_real_estate", label: "Recruitment / Real Estate" },
] as const;

export type VideoType = (typeof VIDEO_TYPES)[number]["label"];
export type VideoTypeId = (typeof VIDEO_TYPES)[number]["id"];
export type ReviewMode = "standard" | "quick_scan" | "delivery_qc" | "film";

export function getVideoTypeLabel(value: string): string {
  return VIDEO_TYPES.find((option) => option.id === value)?.label ??
    value.replaceAll("_", " ");
}

export function getVideoTypeId(label: VideoType): VideoTypeId {
  const option = VIDEO_TYPES.find((item) => item.label === label);
  if (!option) throw new Error(`Unknown video type ${label}.`);
  return option.id;
}

export type AssetCategory =
  | "Main video"
  | "Approved script"
  | "Storyboard Images"
  | "Series Bible"
  | "Editorial Timeline"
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
  filmConsent: {
    footageDestination: string;
    retentionPeriod: string;
    authorizedViewers: string;
    writtenConsent: string;
  };
  deliveryProfileId?: string;
  referenceMaster?: ReviewAsset[];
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

export type ReviewSubmission = Omit<ReviewFormData, "assets" | "referenceMaster"> & {
  assets: Record<AssetCategory, File[]>;
  referenceMaster?: File[];
};

export const ASSET_CATEGORIES: AssetCategory[] = [
  "Main video",
  "Approved script",
  "Storyboard Images",
  "Series Bible",
  "Editorial Timeline",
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
    filmConsent: {
      footageDestination: "",
      retentionPeriod: "",
      authorizedViewers: "",
      writtenConsent: "",
    },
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
      "Storyboard Images": [],
      "Series Bible": [],
      "Editorial Timeline": [],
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
    referenceMaster: data.referenceMaster?.map(({ file }) => file),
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

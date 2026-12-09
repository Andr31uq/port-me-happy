import { Composition, staticFile, type CalculateMetadataFunction } from "remotion";

import { FeatureScene, type FeatureProps } from "./FeatureScene";
import { FEATURES } from "./features";
import { FLOW_FRAMES, MAP_FRAMES } from "./RagScene";
import { Showreel, showreelFrames, type Segment, type ShowreelProps } from "./Showreel";
import { FPS, HEIGHT, WIDTH } from "./theme";
import type { Track } from "./track";

async function loadTrack(clip: string): Promise<Track> {
  const response = await fetch(staticFile(`${clip}.json`));
  if (!response.ok) throw new Error(`No recording for ${clip}: run "npm run capture" first`);
  return (await response.json()) as Track;
}

const featureMetadata: CalculateMetadataFunction<FeatureProps> = async ({ props }) => {
  const track = await loadTrack(props.feature.clip);
  const drawn = props.feature.id === "Rag" ? MAP_FRAMES + FLOW_FRAMES : 0;
  return { durationInFrames: Math.floor(track.duration * FPS) + drawn, props: { ...props, track } };
};

const showreelMetadata: CalculateMetadataFunction<ShowreelProps> = async () => {
  const segments = await Promise.all(
    FEATURES.map(async (feature, index): Promise<Segment> => {
      const { clip, reel } = feature;
      const track = await loadTrack(clip);
      const startAt = (reel.mark ? (track.marks[reel.mark] ?? 0) : 0) + reel.offset;
      const seconds = feature.id === "Rag" ? reel.seconds : Math.min(reel.seconds, track.duration - startAt);
      return { index, track, startAt, frames: Math.floor(seconds * FPS) };
    })
  );
  return { durationInFrames: showreelFrames(segments), props: { segments } };
};

export const RemotionRoot: React.FC = () => (
  <>
    {FEATURES.map((feature) => (
      <Composition
        calculateMetadata={featureMetadata}
        component={FeatureScene}
        defaultProps={{ feature, track: null, startAt: 0, fadeOut: true }}
        durationInFrames={FPS}
        fps={FPS}
        height={HEIGHT}
        id={feature.id}
        key={feature.id}
        width={WIDTH}
      />
    ))}
    <Composition
      calculateMetadata={showreelMetadata}
      component={Showreel}
      defaultProps={{ segments: [] }}
      durationInFrames={FPS}
      fps={FPS}
      height={HEIGHT}
      id="Showreel"
      width={WIDTH}
    />
  </>
);

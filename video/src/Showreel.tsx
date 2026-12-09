import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { Fragment } from "react";

import { Closing, Opening } from "./Cards";
import { FeatureScene } from "./FeatureScene";
import { FEATURES } from "./features";
import { FPS } from "./theme";
import type { Track } from "./track";

export const CARD_FRAMES = 4 * FPS;
export const CLOSING_FRAMES = 5 * FPS;
export const FADE_FRAMES = 15;

export type Segment = { index: number; track: Track; startAt: number; frames: number };
export type ShowreelProps = { segments: Segment[] };

const timing = linearTiming({ durationInFrames: FADE_FRAMES });

export function showreelFrames(segments: Segment[]): number {
  const scenes = segments.reduce((sum, s) => sum + s.frames, 0);
  return CARD_FRAMES + scenes + CLOSING_FRAMES - FADE_FRAMES * (segments.length + 1);
}

/** Opening title, the best seconds of every feature, closing card. */
export const Showreel: React.FC<ShowreelProps> = ({ segments }) => (
  <TransitionSeries>
    <TransitionSeries.Sequence durationInFrames={CARD_FRAMES} name="Titlu">
      <Opening />
    </TransitionSeries.Sequence>
    {segments.map((s) => {
      const feature = FEATURES[s.index];
      return (
        <Fragment key={feature.id}>
          <TransitionSeries.Transition presentation={fade()} timing={timing} />
          <TransitionSeries.Sequence durationInFrames={s.frames} name={feature.title}>
            <FeatureScene fadeOut={false} feature={feature} startAt={s.startAt} track={s.track} />
          </TransitionSeries.Sequence>
        </Fragment>
      );
    })}
    <TransitionSeries.Transition presentation={fade()} timing={timing} />
    <TransitionSeries.Sequence durationInFrames={CLOSING_FRAMES} name="Final">
      <Closing />
    </TransitionSeries.Sequence>
  </TransitionSeries>
);

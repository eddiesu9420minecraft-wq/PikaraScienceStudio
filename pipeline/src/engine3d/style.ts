import {createContext, useContext} from 'react';
import narration from '../data/narration.json';

/**
 * 影片風格（v0.4 美術指導）：同一套動畫程式，依風格決定調色、標註與字幕的設計語言、擬人化角色的呈現方式。
 *
 *   documentary（預設）成熟的科技科普：寫實硬體、電影調色、細線標註、等寬字型的數據標籤；角色以「會說話的硬體」呈現
 *   cinematic          同上，但對比、景深、光暈更強，節奏更快
 *   cartoon            兒童向：原本的擬人化吉祥物、圓潤的大字卡
 *
 * 風格來源：narration.json 的 sequences.<集>.style；沒有寫就是 documentary。配樂的風格規則在 scripts/style_profiles.py。
 */
export type VideoStyle = 'documentary' | 'cinematic' | 'cartoon';
export const STYLES: VideoStyle[] = ['documentary', 'cinematic', 'cartoon'];

export type Grade = {
  /** 對比（1 = 不變） */
  contrast: number;
  /** 飽和度（1 = 不變） */
  saturation: number;
  /** 暗部、亮部分離色調（RGB 偏移，−0.1…0.1）：電影常見的暗部偏青、亮部偏暖 */
  shadowTint: [number, number, number];
  highlightTint: [number, number, number];
  /** 黑位抬升（0 = 純黑；略抬起來像底片） */
  lift: number;
  vignette: number;
  /** 底片顆粒（逐幀確定性雜訊） */
  grain: number;
  /** 畫面邊緣的色散（像素） */
  aberration: number;
};

export type StyleProfile = {
  id: VideoStyle;
  grade: Grade | null;
  exposure: number;
  bloomScale: number;
  dofScale: number;
  /** 擬人化角色：figure = 吉祥物；persona = 以真實硬體模型呈現、說話時有聲紋光環 */
  characters: 'figure' | 'persona';
  /** 標註與字卡的設計語言 */
  ui: 'tech' | 'soft';
  subtitle: {size: number; weight: number; band: number};
};

export const PROFILES: Record<VideoStyle, StyleProfile> = {
  documentary: {
    id: 'documentary',
    grade: {contrast: 1.08, saturation: 0.86, shadowTint: [-0.012, 0.006, 0.022], highlightTint: [0.02, 0.008, -0.018], lift: 0.012, vignette: 0.32, grain: 0.022, aberration: 0.6},
    exposure: 0.88,
    bloomScale: 0.55,
    dofScale: 1.0,
    characters: 'persona',
    ui: 'tech',
    subtitle: {size: 46, weight: 500, band: 0.45},
  },
  cinematic: {
    id: 'cinematic',
    grade: {contrast: 1.16, saturation: 0.92, shadowTint: [-0.02, 0.008, 0.03], highlightTint: [0.03, 0.01, -0.025], lift: 0.008, vignette: 0.42, grain: 0.03, aberration: 1.0},
    exposure: 0.98,
    bloomScale: 0.9,
    dofScale: 1.4,
    characters: 'persona',
    ui: 'tech',
    subtitle: {size: 46, weight: 500, band: 0.5},
  },
  cartoon: {
    id: 'cartoon',
    grade: null,
    exposure: 1.0,
    bloomScale: 1.0,
    dofScale: 1.0,
    characters: 'figure',
    ui: 'soft',
    subtitle: {size: 55, weight: 600, band: 1},
  },
};

type Seq = {style?: string};
const sequences = (narration as unknown as {sequences: Record<string, Seq>}).sequences;

export const styleOf = (epId?: string): VideoStyle => {
  const s = epId ? sequences[epId]?.style : undefined;
  return (STYLES as string[]).includes(s ?? '') ? (s as VideoStyle) : 'documentary';
};

export const StyleContext = createContext<StyleProfile>(PROFILES.documentary);
export const useStyle = () => useContext(StyleContext);

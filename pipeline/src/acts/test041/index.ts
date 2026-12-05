import type {ActEntry} from '../../episode/registry';
import {T41S01} from './S01';
import {T41S02} from './S02';
import {T41S03} from './S03';

/** test041：v0.4 美術方向測試（documentary 風格的 60 秒開場）。 */
export const TEST041_ACTS: ActEntry[] = [
  {id: 's01', component: T41S01, transitionIn: 'self'},
  {id: 's02', component: T41S02, transitionIn: 'self'},
  {id: 's03', component: T41S03, transitionIn: 'self'},
];

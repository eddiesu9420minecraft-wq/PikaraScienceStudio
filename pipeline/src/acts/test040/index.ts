import type {ActEntry} from '../../episode/registry';
import {S01} from './S01';
import {S02} from './S02';
import {S03} from './S03';
import {S04} from './S04';
import {S05} from './S05';
import {S06} from './S06';
import {S07} from './S07';

/** test040《為什麼 GPU 無法完全取代 CPU？》——v0.4.0 示範集（3D 引擎 2.0）。每一幕自行處理進出場（淡入淡出）。 */
export const TEST040_ACTS: ActEntry[] = [
  {id: 's01', component: S01, transitionIn: 'self'},
  {id: 's02', component: S02, transitionIn: 'self'},
  {id: 's03', component: S03, transitionIn: 'self'},
  {id: 's04', component: S04, transitionIn: 'self'},
  {id: 's05', component: S05, transitionIn: 'self'},
  {id: 's06', component: S06, transitionIn: 'self'},
  {id: 's07', component: S07, transitionIn: 'self'},
];

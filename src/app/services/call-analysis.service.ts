import { Injectable } from '@angular/core';
import { BehaviorSubject } from 'rxjs';

export interface CallHistoryItem {
  id: string;
  fileName: string;
  timeLabel: string;
  durationLabel: string;
  riskPercentage: number;
  status: 'danger' | 'warning' | 'safe';
  label: 'خطرة' | 'مشبوهة' | 'آمِنة';
  threat: string;
  transcript: { speaker: string; text: string; timeRange: string }[];
  tactics: string[];
}

@Injectable({
  providedIn: 'root'
})
export class CallAnalysisService {
  private historySubject = new BehaviorSubject<CallHistoryItem[]>([]);
  history$ = this.historySubject.asObservable();

  getHistory(): CallHistoryItem[] {
    return this.historySubject.value;
  }

  upsertHistoryItem(item: CallHistoryItem): void {
    const current = this.historySubject.value;
    const index = current.findIndex(h => h.id === item.id);
    let updated: CallHistoryItem[];

    if (index > -1) {
      updated = [...current];
      updated[index] = item;
    } else {
      updated = [item, ...current];
    }

    this.historySubject.next(updated);
  }

  clearHistory(): void {
    this.historySubject.next([]);
  }
}
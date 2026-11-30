/*import { Component, CUSTOM_ELEMENTS_SCHEMA } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterModule } from '@angular/router';
import { HttpClient } from '@angular/common/http';

@Component({
  selector: 'app-vishing',
  templateUrl: './vishing.page.html',
  styleUrls: ['./vishing.page.scss'],
  standalone: true,
  imports: [CommonModule, RouterModule],
  schemas: [CUSTOM_ELEMENTS_SCHEMA]
})
export class VishingPage {
  private apiUrl = 'http://127.0.0.1:8000/predict'; 
  isLoading: boolean = false;
  analysisResult: any = null;

  constructor(private http: HttpClient) {}

  analyzeCall(audioFileOrData: any) {
    this.isLoading = true;
    const formData = new FormData();
    formData.append('file', audioFileOrData);

    this.http.post(this.apiUrl, formData).subscribe({
      next: (response: any) => {
        this.isLoading = false;
        this.analysisResult = response;
        console.log('✅ تم الفحص بنجاح:', response);
      },
      error: (error) => {
        this.isLoading = false;
        console.error('❌ حدث خطأ أثناء الاتصال بالسيرفر:', error);
      }
    });
  }
}
  */

/*
import { Component, CUSTOM_ELEMENTS_SCHEMA } from '@angular/core';
import { CommonModule } from '@angular/common';
import { IonContent } from '@ionic/angular';
import { addIcons } from 'ionicons';
import { micOutline, chevronForwardOutline, arrowForwardOutline, cloudUploadOutline } from 'ionicons/icons';
import { RouterModule } from '@angular/router'; 
import { HttpClient } from '@angular/common/http';

@Component({
  selector: 'app-vishing',
  templateUrl: './vishing.page.html',
  styleUrls: ['./vishing.page.scss'],
  standalone: true,
  imports: [CommonModule, IonContent, RouterModule],
  schemas: [CUSTOM_ELEMENTS_SCHEMA]
})
export class VishingPage {
  currentScreen: 'home' | 'report' = 'home';
  isListening: boolean = false;
  isLoading: boolean = false;
  riskPercentage: number = 0;
  riskSummaryText: string = 'جاري تحليل نمط المحادثة...';
  
  // تغيير نوع المتغير ليكون مصفوفة من الكائنات (speaker و text) لسهولة العرض في HTML
  transcriptLines: { speaker: string; text: string }[] = [];
  detectedTactics: { label: string; type: string }[] = [];

  constructor(private http: HttpClient) {
    addIcons({ micOutline, chevronForwardOutline, arrowForwardOutline, cloudUploadOutline });
  }

  toggleLiveAnalysis() {
    this.isListening = !this.isListening;
    if (this.isListening) {
      this.currentScreen = 'report';
      this.resetReport();
      this.simulateRealTimeCall();
    }
  }

  resetReport() {
    this.riskPercentage = 0;
    this.riskSummaryText = 'جاري الاستماع ورصد التكتيكات...';
    this.transcriptLines = [];
    this.detectedTactics = [];
  }

  simulateRealTimeCall() {
    const steps = [
      { delay: 1000, risk: 35, summary: "تم رصد ادعاء صفة رسمية...", line: { speaker: "المتصل", text: "السلام عليكم، معك موظف من البنك." }, tactics: [{ label: "انتحال صفة", type: "danger" }] },
      { delay: 3000, risk: 87, summary: "طلب خطير (رمز التحقق) - خطورة عالية!", line: { speaker: "المتصل", text: "اعطني رمز التحقق وصلك الحين." }, tactics: [{ label: "طلب OTP", type: "danger" }] }
    ];

    steps.forEach(step => {
      setTimeout(() => {
        if (this.currentScreen === 'report') {
          this.riskPercentage = step.risk;
          this.riskSummaryText = step.summary;
          this.transcriptLines.push(step.line);
          this.detectedTactics = step.tactics;
        }
      }, step.delay);
    });
  }

  onFileSelected(event: any) {
    const file = event.target.files[0];
    if (file) {
      console.log('تم اختيار الملف:', file.name);
      this.currentScreen = 'report';
      this.resetReport();
      this.isLoading = true;
      this.riskSummaryText = 'جاري تحليل الملف واستخراج النص عبر نموذج Whisper...';

      const formData = new FormData();
      formData.append('file', file);

      this.http.post('http://127.0.0.1:8000/api/analyze', formData).subscribe({
        next: (response: any) => {
          console.log('نتيجة التحليل من السيرفر:', response);
          
          // إيقاف شاشة التحميل فور وصول البيانات
          this.isLoading = false; 

          // تحديث نسبة الخطر والملخص
          this.riskPercentage = response.risk_percentage || 88;
          this.riskSummaryText = response.threat || "تم اكتشاف مؤشرات احتيال مصرفي.";
          
          // تعبئة الحوار مباشرة من استجابة السيرفر
          this.transcriptLines = response.transcript || [];

          // تعبئة التكتيكات المرصودة
          this.detectedTactics = (response.tactics || []).map((t: string) => ({ 
            label: t, 
            type: 'danger' 
          }));
        },
        error: (error) => {
          console.error('خطأ في الاتصال بالخادم:', error);
          this.isLoading = false;
          this.riskSummaryText = 'فشل الاتصال بالخادم المحلي!';
          alert('تأكد من تشغيل سيرفر بايثون (uvicorn).');
        }
      });
    }
    event.target.value = '';
  }

  handleFileUpload(event: any) {
    this.onFileSelected(event);
  }

  calculateDashOffset(): number {
    const radius = 56;
    const circumference = 2 * Math.PI * radius;
    return circumference - (this.riskPercentage / 100) * circumference;
  }

  getRiskColor(): string {
    return this.riskPercentage >= 70 ? '#FF5A5F' : '#2AD8B4';
  }

  saveReport() {
    alert('تم حفظ التقرير بنجاح!');
  }
}
  */
 
import { Component, CUSTOM_ELEMENTS_SCHEMA, OnDestroy, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { IonContent, IonIcon, IonSpinner } from '@ionic/angular';
import { addIcons } from 'ionicons';
import {
  micOutline,
  chevronForwardOutline,
  arrowForwardOutline,
  cloudUploadOutline
} from 'ionicons/icons';
import { RouterModule } from '@angular/router';
import { HttpClient } from '@angular/common/http';
import { CallAnalysisService, CallHistoryItem } from '../services/call-analysis.service';

@Component({
  selector: 'app-vishing',
  templateUrl: './vishing.page.html',
  styleUrls: ['./vishing.page.scss'],
  standalone: true,
  imports: [CommonModule, IonContent, IonIcon, IonSpinner, RouterModule],
  schemas: [CUSTOM_ELEMENTS_SCHEMA]
})
export class VishingPage implements OnDestroy {
  currentScreen: 'home' | 'report' = 'home';
  isAnalyzingLive: boolean = false;
  isProcessingChunk: boolean = false;

  riskPercentage: number = 0;
  riskStatus: 'danger' | 'warning' | 'safe' = 'safe';
  riskLabel: 'خطرة' | 'مشبوهة' | 'آمِنة' = 'آمِنة';
  riskSummaryText: string = 'بانتظار رفع مكالمة للتحليل...';

  transcriptLines: { speaker: string; text: string; timeRange: string }[] = [];
  detectedTactics: { label: string; type: string }[] = [];
  historyItems: CallHistoryItem[] = [];

  private nextChunkTimer: any = null;
  private activeFile: File | null = null;
  private activeSessionId: string = '';
  private currentChunkIndex: number = 0;
  private cumulativeText: string = '';
  private lastSpeaker: string = 'المتصل';
  private totalDurationSec: number = 0;

  //private readonly apiUrl = 'http://127.0.0.1:8000/api/analyze-chunk';
  //private readonly apiUrl = 'https://zippy-clapper-oversleep.ngrok-free.dev/api/analyze-chunk';
  private readonly apiUrl = 'https://zippy-clapper-oversleep.ngrok-free.dev/api/analyze-chunk';
  
  constructor(
    private http: HttpClient,
    private analysisService: CallAnalysisService,
    private cdr: ChangeDetectorRef
  ) {
    addIcons({
      micOutline,
      chevronForwardOutline,
      arrowForwardOutline,
      cloudUploadOutline
    });

    this.analysisService.history$.subscribe(items => {
      this.historyItems = items;
    });
  }

  ngOnDestroy(): void {
    this.stopTimer();
  }

  private stopTimer(): void {
    if (this.nextChunkTimer) {
      clearTimeout(this.nextChunkTimer);
      this.nextChunkTimer = null;
    }
  }

  resetReport(): void {
    this.stopTimer();
    this.isAnalyzingLive = false;
    this.isProcessingChunk = false;
    this.riskPercentage = 0;
    this.riskStatus = 'safe';
    this.riskLabel = 'آمِنة';
    this.riskSummaryText = 'جاري البدء الفوري بتحليل أول 5 ثوانٍ...';
    this.transcriptLines = [];
    this.detectedTactics = [];
    this.cumulativeText = '';
    this.lastSpeaker = 'المتصل';
    this.currentChunkIndex = 0;
    this.totalDurationSec = 0;
  }

  onFileSelected(event: any): void {
    const file: File | undefined = event?.target?.files?.[0];
    if (!file) return;

    this.resetReport();
    this.activeFile = file;
    this.activeSessionId = `${Date.now()}_${file.name}`;
    this.currentScreen = 'report';
    this.isAnalyzingLive = true;

    const now = new Date();
    const timeLabel = `اليوم · ${now.toLocaleTimeString('ar-SA', { hour: '2-digit', minute: '2-digit' })}`;

    // إضافة السجل فوراً وقت الرفع
    this.analysisService.upsertHistoryItem({
      id: this.activeSessionId,
      fileName: file.name,
      timeLabel,
      durationLabel: 'جاري الحساب...',
      riskPercentage: 0,
      status: 'safe',
      label: 'آمِنة',
      threat: this.riskSummaryText,
      transcript: [],
      tactics: []
    });

    this.cdr.detectChanges();

    // إرسال المقطع الأول فوراً بدون انتظار
    setTimeout(() => {
      this.analyzeNextChunk(true);
    }, 0);

    if (event?.target) {
      event.target.value = '';
    }
  }

  private analyzeNextChunk(isFirstChunk: boolean): void {
    if (!this.activeFile || !this.isAnalyzingLive) return;

    this.isProcessingChunk = true;
    const formData = new FormData();
    formData.append('file', this.activeFile);
    formData.append('chunk_index', String(this.currentChunkIndex));
    formData.append('cumulative_text', this.cumulativeText);
    formData.append('last_speaker', this.lastSpeaker);

    this.http.post<any>(this.apiUrl, formData).subscribe({
      next: (res) => {
        this.isProcessingChunk = false;

        if (res?.done && !res?.text) {
          this.isAnalyzingLive = false;
          this.syncHistoryItem();
          this.cdr.detectChanges();
          return;
        }

        if (typeof res?.total_duration === 'number') {
          this.totalDurationSec = res.total_duration;
        }

        const spokenText = (res?.text || '').trim();
        const timeRange = `${res?.start_sec ?? this.currentChunkIndex * 5}ث - ${res?.end_sec ?? (this.currentChunkIndex + 1) * 5}ث`;
        const turns: { speaker: string; text: string }[] = Array.isArray(res?.turns) ? res.turns : [];

        if (res?.last_speaker) {
          this.lastSpeaker = res.last_speaker;
        }

        if (turns.length > 0) {
          this.cumulativeText = `${this.cumulativeText} ${spokenText}`.trim();
          const newLines = turns.map(turn => ({
            speaker: turn.speaker || 'المتصل',
            text: turn.text,
            timeRange
          }));
          this.transcriptLines = [...this.transcriptLines, ...newLines];
        } else if (spokenText) {
          this.cumulativeText = `${this.cumulativeText} ${spokenText}`.trim();
          this.transcriptLines = [
            ...this.transcriptLines,
            { speaker: 'المتصل', text: spokenText, timeRange }
          ];
        } else if (isFirstChunk) {
          this.transcriptLines = [
            ...this.transcriptLines,
            { speaker: 'النظام', text: '(لم يُرصد كلام واضح في أول 5 ثوانٍ)', timeRange }
          ];
        }

        this.riskPercentage = typeof res?.risk_percentage === 'number' ? res.risk_percentage : this.riskPercentage;
        this.riskStatus = res?.status || this.getStatusFromRisk(this.riskPercentage);
        this.riskLabel = res?.label || this.getLabelFromRisk(this.riskPercentage);
        this.riskSummaryText = res?.threat || 'تم تحديث التحليل.';

        const incomingTactics: string[] = Array.isArray(res?.tactics) ? res.tactics : [];
        this.detectedTactics = incomingTactics.map(label => ({
          label,
          type: this.riskStatus
        }));

        this.syncHistoryItem();
        this.cdr.detectChanges();

        if (res?.has_more) {
          this.currentChunkIndex += 1;
          this.nextChunkTimer = setTimeout(() => {
            this.analyzeNextChunk(false);
          }, 5000);
        } else {
          this.isAnalyzingLive = false;
          this.cdr.detectChanges();
        }
      },
      error: (err) => {
        console.error('خطأ أثناء تحليل المقطع:', err);
        this.isProcessingChunk = false;
        this.isAnalyzingLive = false;
        this.riskSummaryText = 'تعذر الاتصال بخادم التحليل على المنفذ 8000.';
        this.cdr.detectChanges();
      }
    });
  }

  private syncHistoryItem(): void {
    if (!this.activeFile || !this.activeSessionId) return;

    const existing = this.historyItems.find(h => h.id === this.activeSessionId);
    const mins = Math.floor(this.totalDurationSec / 60);
    const secs = Math.round(this.totalDurationSec % 60);
    const durationLabel = this.totalDurationSec > 0
      ? `${mins}:${secs < 10 ? '0' + secs : secs} د`
      : existing?.durationLabel || '0:05 د';

    this.analysisService.upsertHistoryItem({
      id: this.activeSessionId,
      fileName: this.activeFile.name,
      timeLabel: existing?.timeLabel || 'الآن',
      durationLabel,
      riskPercentage: this.riskPercentage,
      status: this.riskStatus,
      label: this.riskLabel,
      threat: this.riskSummaryText,
      transcript: [...this.transcriptLines],
      tactics: this.detectedTactics.map(t => t.label)
    });
  }

  openHistoryReport(item: CallHistoryItem): void {
    this.stopTimer();
    this.isAnalyzingLive = false;
    this.isProcessingChunk = false;
    this.riskPercentage = item.riskPercentage;
    this.riskStatus = item.status;
    this.riskLabel = item.label;
    this.riskSummaryText = item.threat;
    this.transcriptLines = [...item.transcript];
    this.detectedTactics = item.tactics.map(label => ({
      label,
      type: item.status
    }));
    this.currentScreen = 'report';
  }

  getStatusFromRisk(risk: number): 'danger' | 'warning' | 'safe' {
    if (risk >= 70) return 'danger';
    if (risk >= 40) return 'warning';
    return 'safe';
  }

  getLabelFromRisk(risk: number): 'خطرة' | 'مشبوهة' | 'آمِنة' {
    if (risk >= 70) return 'خطرة';
    if (risk >= 40) return 'مشبوهة';
    return 'آمِنة';
  }

  getRiskColor(): string {
    if (this.riskPercentage >= 70) return '#FF5A5F';
    if (this.riskPercentage >= 40) return '#F5A623';
    return '#2AD8B4';
  }

  saveReport(): void {
    this.syncHistoryItem();
    alert('تم حفظ التقرير في السجل بنجاح.');
  }
}
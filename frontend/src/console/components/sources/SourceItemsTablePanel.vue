<script setup lang="ts">
import { computed, ref } from "vue";
import { useI18n } from "vue-i18n";
import {
  CirclePlay,
  Download,
  FileText,
  Globe2,
  Pencil,
  Trash2,
  XCircle,
} from "@lucide/vue";

import type {
  SourceItemRow,
  SourceTone,
} from "@/console/services/source-workspace";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/shared/components/ui/alert-dialog";
import { Badge } from "@/shared/components/ui/badge";
import { Button } from "@/shared/components/ui/button";
import { Checkbox } from "@/shared/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/shared/components/ui/dialog";
import { Input } from "@/shared/components/ui/input";
import { Label } from "@/shared/components/ui/label";
import { Progress } from "@/shared/components/ui/progress";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/shared/components/ui/table";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/shared/components/ui/tooltip";

// 复选框三态值：全选 / 部分选中 / 全不选
type CheckboxValue = boolean | "indeterminate";

const props = defineProps<{
  sourceType: "local-file" | "web-crawl";
  rows: SourceItemRow[];
  selectedItemUids: string[];
  isLoading?: boolean;
  isMutating?: boolean;
}>();

const emit = defineEmits<{
  (event: "updateSelection", itemUids: string[]): void;
  (event: "indexItems", itemUids: string[]): void;
  (event: "pauseItems", itemUids: string[]): void;
  (event: "resumeItems", itemUids: string[]): void;
  (event: "downloadItem", itemUid: string): void;
  (event: "renameItem", itemUid: string, title: string): void;
  (event: "deleteItems", itemUids: string[]): void;
}>();

const { t } = useI18n();

// 弹窗状态
const renameOpen = ref(false);
const renameTarget = ref<SourceItemRow | null>(null);
const renameTitle = ref("");
const deleteOpen = ref(false);
const deleteTargetUids = ref<string[]>([]);
const retryingDeletion = computed(
  () =>
    deleteTargetUids.value.length === 1 &&
    props.rows.some(
      (row) =>
        row.uid === deleteTargetUids.value[0] && row.status === "deleting",
    ),
);

const isWebCrawl = computed(() => props.sourceType === "web-crawl");
const entityLabel = computed(() =>
  isWebCrawl.value
    ? t("sources.itemsTable.pages")
    : t("sources.itemsTable.files"),
);
const selectedUidSet = computed(() => new Set(props.selectedItemUids));
const selectableRows = computed(() =>
  props.rows.filter(
    (row) => row.canDelete || row.canIndex || row.canPause || row.canResume,
  ),
);
const selectedRows = computed(() =>
  selectableRows.value.filter((row) => selectedUidSet.value.has(row.uid)),
);
const selectedLabel = computed(() =>
  t("sources.itemsTable.selected", {
    count: selectedRows.value.length,
    entity: entityLabel.value,
  }),
);
// 表头复选框三态：全选 true / 部分 indeterminate / 全不选 false
const headerChecked = computed<CheckboxValue>(() => {
  if (!props.rows.length || !selectedRows.value.length) {
    return false;
  }

  if (selectedRows.value.length === selectableRows.value.length) {
    return true;
  }

  return "indeterminate";
});

// 批量操作按钮启用判定：已选行中只要有一条可操作即启用
const canBulkIndex = computed(() =>
  selectedRows.value.some((row) => row.canIndex),
);
const canBulkDelete = computed(() =>
  selectedRows.value.some((row) => row.canDelete),
);

function toggleAll(value: CheckboxValue): void {
  const next = new Set(props.selectedItemUids);

  if (normalizeChecked(value)) {
    for (const row of selectableRows.value) {
      next.add(row.uid);
    }
  } else {
    for (const row of props.rows) {
      next.delete(row.uid);
    }
  }

  emit("updateSelection", Array.from(next));
}

function toggleRow(row: SourceItemRow, value: CheckboxValue): void {
  const next = new Set(props.selectedItemUids);

  if (normalizeChecked(value)) {
    next.add(row.uid);
  } else {
    next.delete(row.uid);
  }

  emit("updateSelection", Array.from(next));
}

function handleToggleAll(value: CheckboxValue): void {
  toggleAll(value);
}

function handleToggleRow(row: SourceItemRow, value: CheckboxValue): void {
  toggleRow(row, value);
}

function normalizeChecked(value: CheckboxValue): boolean {
  return value === true;
}

// 对已选行中满足条件的子项执行批量操作，避免重复 emit
function emitForSelected(
  eventName: "indexItems" | "pauseItems" | "resumeItems",
  predicate: (row: SourceItemRow) => boolean,
): void {
  const itemUids = selectedRows.value.filter(predicate).map((row) => row.uid);

  if (!itemUids.length) {
    return;
  }

  if (eventName === "indexItems") {
    emit("indexItems", itemUids);
  } else if (eventName === "pauseItems") {
    emit("pauseItems", itemUids);
  } else {
    emit("resumeItems", itemUids);
  }
}

function openRename(row: SourceItemRow): void {
  renameTarget.value = row;
  renameTitle.value = row.title;
  renameOpen.value = true;
}

function submitRename(): void {
  const title = renameTitle.value.trim();

  if (renameTarget.value && title) {
    emit("renameItem", renameTarget.value.uid, title);
  }

  renameOpen.value = false;
}

function openDelete(itemUids: string[]): void {
  deleteTargetUids.value = itemUids;
  deleteOpen.value = itemUids.length > 0;
}

function submitDelete(): void {
  if (deleteTargetUids.value.length) {
    emit("deleteItems", deleteTargetUids.value);
  }

  deleteOpen.value = false;
  deleteTargetUids.value = [];
}

// 状态徽标色调映射
function badgeClass(tone: SourceTone): string {
  if (tone === "success") {
    return "border-emerald-400/25 bg-emerald-400/10 text-emerald-200";
  }

  if (tone === "warning") {
    return "border-yellow-300/25 bg-yellow-300/10 text-yellow-100";
  }

  if (tone === "danger") {
    return "border-red-400/25 bg-red-400/10 text-red-100";
  }

  return "border-(--line-soft) bg-(--surface-panel-soft) text-(--text-muted)";
}

function deleteAction(row: SourceItemRow) {
  return row.status === "deleting"
    ? t("sources.service.retryDelete")
    : t("sources.common.actions.delete");
}

function rowProcessAction(row: SourceItemRow): string {
  if (row.canPause) {
    return t("sources.common.actions.pause");
  }

  if (row.canResume) {
    return t("sources.common.actions.resume");
  }

  return row.status === "completed"
    ? t("sources.service.jobs.reindex")
    : t("sources.common.actions.index");
}
</script>

<template>
  <TooltipProvider :delay-duration="400" :skip-delay-duration="200">
    <!-- source item table 主体 -->
    <section class="console-table-panel">
      <!-- 批操作栏 -->
      <div
        class="flex min-h-13 items-center justify-between gap-4 border-b border-(--line-soft) bg-[#111215] px-4 max-[760px]:grid max-[760px]:py-3"
      >
        <div class="flex items-center gap-3">
          <strong class="text-[13px] text-(--text-strong)">
            {{ selectedLabel }}
          </strong>
          <span class="h-5 w-px bg-(--line)"></span>
          <span class="text-xs text-(--text-faint)">
            {{ t("sources.itemsTable.batchHelp") }}
          </span>
        </div>
        <div class="flex flex-wrap justify-end gap-2 max-[760px]:justify-start">
          <Button
            type="button"
            :aria-label="
              t('sources.itemsTable.indexSelectedAria', {
                entity: entityLabel,
              })
            "
            variant="outline"
            size="sm"
            :disabled="isMutating || !canBulkIndex"
            @click="emitForSelected('indexItems', (row) => row.canIndex)"
          >
            <CirclePlay class="size-4" />
            {{ t("sources.common.actions.index") }}
          </Button>
          <Button
            type="button"
            :aria-label="
              t('sources.itemsTable.deleteSelectedAria', {
                entity: entityLabel,
              })
            "
            variant="outline"
            size="sm"
            class="border-red-400/35 text-red-100 hover:bg-red-400/10"
            :disabled="isMutating || !canBulkDelete"
            @click="
              openDelete(
                selectedRows
                  .filter((row) => row.canDelete)
                  .map((row) => row.uid),
              )
            "
          >
            <Trash2 class="size-4" />
            {{ t("sources.common.actions.delete") }}
          </Button>
        </div>
      </div>

      <Table class="console-scrollbar min-w-[58rem] table-fixed">
        <colgroup>
          <col class="w-12" />
          <col class="w-[34%]" />
          <col class="w-[10.5rem]" />
          <col class="w-[8rem]" />
          <col class="w-[12rem]" />
          <col class="w-[11.5rem]" />
        </colgroup>

        <!-- table header -->
        <TableHeader>
          <TableRow>
            <TableHead class="text-center">
              <Checkbox
                :model-value="headerChecked"
                :aria-label="
                  t('sources.itemsTable.selectAllAria', {
                    entity: entityLabel,
                  })
                "
                class="mx-auto"
                :disabled="isLoading || !selectableRows.length"
                @update:model-value="handleToggleAll"
              />
            </TableHead>
            <TableHead>
              {{
                isWebCrawl
                  ? t("sources.itemsTable.columns.page")
                  : t("sources.itemsTable.columns.file")
              }}
            </TableHead>
            <TableHead>{{ t("sources.itemsTable.columns.updated") }}</TableHead>
            <TableHead>{{ t("sources.itemsTable.columns.status") }}</TableHead>
            <TableHead>{{
              t("sources.itemsTable.columns.indexing")
            }}</TableHead>
            <TableHead class="text-center">
              {{ t("sources.itemsTable.columns.actions") }}
            </TableHead>
          </TableRow>
        </TableHeader>

        <TableBody>
          <!-- 加载进度条 -->
          <TableRow v-if="isLoading">
            <TableCell colspan="6" class="h-24 text-center text-(--text-muted)">
              {{ t("sources.itemsTable.loading") }}
            </TableCell>
          </TableRow>

          <TableRow v-else-if="rows.length === 0">
            <TableCell colspan="6" class="h-24 text-center text-(--text-muted)">
              {{ t("sources.itemsTable.empty") }}
            </TableCell>
          </TableRow>

          <TableRow v-for="row in rows" v-else :key="row.uid">
            <TableCell class="text-center">
              <Checkbox
                :disabled="row.status === 'deleting' && !row.canDelete"
                :model-value="selectedUidSet.has(row.uid)"
                :aria-label="
                  t('sources.itemsTable.selectRowAria', { title: row.title })
                "
                class="mx-auto"
                @update:model-value="handleToggleRow(row, $event)"
              />
            </TableCell>
            <TableCell>
              <div class="grid min-w-0 gap-1">
                <div class="flex min-w-0 items-center gap-2">
                  <Globe2
                    v-if="isWebCrawl"
                    class="size-4 shrink-0 text-blue-300"
                  />
                  <FileText v-else class="size-4 shrink-0 text-blue-300" />
                  <strong class="truncate">{{ row.title }}</strong>
                </div>
                <span
                  v-if="isWebCrawl"
                  class="truncate text-xs text-(--text-faint)"
                >
                  {{ row.displayOrigin }}
                </span>
              </div>
            </TableCell>

            <TableCell>{{ row.updatedLabel }}</TableCell>
            <TableCell>
              <Badge :class="badgeClass(row.statusTone)">
                {{ row.statusLabel }}
              </Badge>
            </TableCell>

            <TableCell>
              <!-- indexing 进度条 -->
              <span v-if="row.status === 'deleting'">—</span>
              <div
                v-else-if="row.progress !== null"
                class="flex w-40 items-center gap-2"
              >
                <Progress
                  class="h-1.5 bg-(--surface-panel-soft)"
                  :model-value="row.progress"
                />
                <span class="w-8 text-right text-[11px] text-(--text-faint)">
                  {{ row.progress }}%
                </span>
              </div>
              <span v-else-if="row.showProgress">{{ row.statusLabel }}</span>
              <span
                v-else-if="row.status === 'completed'"
                class="text-xs text-emerald-200"
              >
                {{ t("sources.itemsTable.ready") }}
              </span>
              <span v-else class="text-xs text-(--text-faint)">
                {{ t("sources.itemsTable.notIndexed") }}
              </span>
            </TableCell>
            <TableCell>
              <!-- Action 栏 -->
              <div class="flex items-center justify-center gap-1">
                <Tooltip>
                  <TooltipTrigger as-child>
                    <Button
                      type="button"
                      :aria-label="
                        t('sources.itemsTable.actionAria', {
                          action: rowProcessAction(row),
                          title: row.title,
                        })
                      "
                      variant="ghost"
                      size="icon-sm"
                      :disabled="
                        isMutating ||
                        (!row.canIndex && !row.canPause && !row.canResume)
                      "
                      @click="
                        row.canPause
                          ? emit('pauseItems', [row.uid])
                          : row.canResume
                            ? emit('resumeItems', [row.uid])
                            : emit('indexItems', [row.uid])
                      "
                    >
                      <XCircle v-if="row.canPause" class="size-4" />
                      <CirclePlay v-else class="text-primary size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>
                    {{ rowProcessAction(row) }}
                  </TooltipContent>
                </Tooltip>

                <Tooltip v-if="row.canDownload">
                  <TooltipTrigger as-child>
                    <Button
                      type="button"
                      :aria-label="
                        t('sources.itemsTable.actionAria', {
                          action: t('sources.common.actions.download'),
                          title: row.title,
                        })
                      "
                      variant="ghost"
                      size="icon-sm"
                      :disabled="isMutating"
                      @click="emit('downloadItem', row.uid)"
                    >
                      <Download class="size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>
                    {{ t("sources.common.actions.download") }}
                  </TooltipContent>
                </Tooltip>

                <Tooltip>
                  <TooltipTrigger as-child>
                    <Button
                      type="button"
                      :aria-label="
                        t('sources.itemsTable.actionAria', {
                          action: t('sources.common.actions.rename'),
                          title: row.title,
                        })
                      "
                      variant="ghost"
                      size="icon-sm"
                      :disabled="isMutating || !row.canRename"
                      @click="openRename(row)"
                    >
                      <Pencil class="size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>
                    {{ t("sources.common.actions.rename") }}
                  </TooltipContent>
                </Tooltip>

                <Tooltip>
                  <TooltipTrigger as-child>
                    <Button
                      type="button"
                      :aria-label="
                        t('sources.itemsTable.actionAria', {
                          action: deleteAction(row),
                          title: row.title,
                        })
                      "
                      variant="ghost"
                      size="icon-sm"
                      class="text-red-100 hover:bg-red-400/10 hover:text-red-100"
                      :disabled="isMutating || !row.canDelete"
                      @click="openDelete([row.uid])"
                    >
                      <Trash2 class="size-4" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>
                    {{ deleteAction(row) }}
                  </TooltipContent>
                </Tooltip>
              </div>
            </TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </section>
  </TooltipProvider>

  <!-- 重命名弹窗 -->
  <Dialog v-model:open="renameOpen">
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{{ t("sources.itemsTable.renameTitle") }}</DialogTitle>
      </DialogHeader>
      <div class="grid gap-2 py-2">
        <Label for="source-item-title">
          {{ t("sources.itemsTable.titleField") }}
        </Label>
        <Input
          id="source-item-title"
          v-model="renameTitle"
          @keyup.enter="submitRename"
        />
      </div>
      <DialogFooter>
        <Button
          type="button"
          :aria-label="t('sources.itemsTable.cancelRenameAria')"
          variant="outline"
          @click="renameOpen = false"
        >
          {{ t("sources.common.actions.cancel") }}
        </Button>
        <Button
          type="button"
          :aria-label="t('sources.itemsTable.confirmRenameAria')"
          :disabled="isMutating || !renameTitle.trim()"
          @click="submitRename"
        >
          {{ t("sources.common.actions.rename") }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>

  <!-- 删除确认弹窗 -->
  <AlertDialog v-model:open="deleteOpen">
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {{
            retryingDeletion
              ? t("sources.service.retryDelete")
              : t("sources.itemsTable.deleteTitle")
          }}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {{ t("sources.itemsTable.deleteDescription") }}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel>
          {{ t("sources.common.actions.cancel") }}
        </AlertDialogCancel>
        <AlertDialogAction
          class="bg-red-500 text-white hover:bg-red-500/90"
          @click="submitDelete"
        >
          {{
            retryingDeletion
              ? t("sources.service.retryDelete")
              : t("sources.common.actions.delete")
          }}
        </AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
</template>
